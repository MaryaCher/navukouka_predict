from io import BytesIO
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    PageBreak,
)


# ============================================================
# FONTS
# ============================================================

FONT_CANDIDATES = [
    # Windows — Arial (есть всегда, поддерживает кириллицу)
    (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")),
    # Windows — Times New Roman
    (Path("C:/Windows/Fonts/times.ttf"), Path("C:/Windows/Fonts/timesbd.ttf")),
    # Linux — DejaVu
    (
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ),
]


def _register_fonts() -> tuple[str, str]:
    for regular_path, bold_path in FONT_CANDIDATES:
        if regular_path.exists() and bold_path.exists():
            try:
                pdfmetrics.registerFont(
                    TTFont("CyrillicFont", str(regular_path))
                )
                pdfmetrics.registerFont(
                    TTFont("CyrillicFont-Bold", str(bold_path))
                )
                return "CyrillicFont", "CyrillicFont-Bold"
            except Exception:
                continue

    return "Helvetica", "Helvetica-Bold"


# ============================================================
# HELPERS
# ============================================================

def _format_number(value: Any) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number.is_integer():
        return f"{int(number):,}".replace(",", " ")
    return f"{number:,.4f}".rstrip("0").rstrip(".").replace(",", " ")


def _format_percent(value: Any) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number <= 1:
        number *= 100
    return f"{number:.2f}%"


# ============================================================
# BUILD REPORT
# ============================================================

def build_analytics_report(
    data: dict[str, Any],
    predictions_list: list[dict[str, Any]] | None = None,
) -> bytes:
    """
    Принимает dict от get_model_analytics и (опционально) список
    прогнозов для таблицы «профиль → вероятность → класс».
    Возвращает PDF в виде bytes.
    """

    font_regular, font_bold = _register_fonts()

    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title="Отчёт по модели",
        author="NAVUKOUKA",
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "Title",
        parent=styles["Title"],
        fontName=font_bold,
        fontSize=20,
        leading=24,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#111111"),
        spaceAfter=10,
    )

    h2_style = ParagraphStyle(
        "H2",
        parent=styles["Heading2"],
        fontName=font_bold,
        fontSize=14,
        leading=18,
        textColor=colors.HexColor("#111111"),
        spaceBefore=14,
        spaceAfter=8,
    )

    body_style = ParagraphStyle(
        "Body",
        parent=styles["BodyText"],
        fontName=font_regular,
        fontSize=10,
        leading=14,
        textColor=colors.HexColor("#222222"),
    )

    small_style = ParagraphStyle(
        "Small",
        parent=body_style,
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor("#666666"),
    )

    story = []

    model = data.get("model") or {}
    dataset = data.get("dataset") or {}
    features = data.get("features") or {}
    predictions = data.get("predictions") or {}
    insights = data.get("insights") or []

    # ---------- Титул ----------
    story.append(Paragraph("Отчёт по модели", title_style))
    story.append(
        Paragraph(
            f"Версия: <b>{model.get('version', '—')}</b> · "
            f"ID в БД: <b>{model.get('id', '—')}</b>",
            body_style,
        )
    )
    story.append(
        Paragraph(
            f"Целевая переменная: <b>{dataset.get('target', '—')}</b> · "
            f"Статус: <b>{model.get('status', '—')}</b>",
            body_style,
        )
    )
    story.append(
        Paragraph(
            f"Дата создания модели: {model.get('created_at', '—')}",
            small_style,
        )
    )
    story.append(Spacer(1, 8))

    # ---------- Метрики качества ----------
    metrics = model.get("metrics") or {}

    story.append(Paragraph("Показатели качества модели", h2_style))

    if metrics:
        metric_rows = [["Метрика", "Значение"]]
        for name, value in metrics.items():
            metric_rows.append([str(name), _format_number(value)])

        metric_table = Table(metric_rows, colWidths=[80 * mm, 90 * mm])
        metric_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#19D3C5")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#111111")),
                    ("FONTNAME", (0, 0), (-1, 0), font_bold),
                    ("FONTNAME", (0, 1), (-1, -1), font_regular),
                    ("FONTSIZE", (0, 0), (-1, -1), 10),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#999999")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(metric_table)
    else:
        story.append(
            Paragraph("Метрики качества для этой модели отсутствуют.", body_style)
        )

    story.append(Spacer(1, 6))

    # ---------- Датасет ----------
    story.append(Paragraph("Обучающий датасет", h2_style))

    dataset_rows = [
        ["Показатель", "Значение"],
        ["Всего записей", _format_number(dataset.get("rows"))],
        ["Признаков", _format_number(dataset.get("features"))],
        ["Целевая переменная", dataset.get("target", "—")],
        ["Положительный класс", dataset.get("positive_class", "—")],
    ]

    dataset_table = Table(dataset_rows, colWidths=[80 * mm, 90 * mm])
    dataset_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#19D3C5")),
                ("FONTNAME", (0, 0), (-1, 0), font_bold),
                ("FONTNAME", (0, 1), (-1, -1), font_regular),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#999999")),
            ]
        )
    )
    story.append(dataset_table)

    story.append(Spacer(1, 6))

    # ---------- Результаты прогнозирования (сводка) ----------
    story.append(Paragraph("Результаты прогнозирования", h2_style))

    total_predictions = predictions.get("total", 0)

    if total_predictions:
        pred_rows = [
            ["Показатель", "Значение"],
            ["Всего прогнозов", _format_number(total_predictions)],
            [
                "Средняя прогнозная вероятность",
                _format_percent(predictions.get("average_probability")),
            ],
        ]
        pred_table = Table(pred_rows, colWidths=[80 * mm, 90 * mm])
        pred_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#19D3C5")),
                    ("FONTNAME", (0, 0), (-1, 0), font_bold),
                    ("FONTNAME", (0, 1), (-1, -1), font_regular),
                    ("FONTSIZE", (0, 0), (-1, -1), 10),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#999999")),
                ]
            )
        )
        story.append(pred_table)

        distribution = predictions.get("probability_distribution") or []
        if distribution:
            story.append(Spacer(1, 8))
            story.append(
                Paragraph("Распределение прогнозных вероятностей", body_style)
            )
            dist_rows = [["Диапазон", "Количество"]]
            for item in distribution:
                dist_rows.append(
                    [
                        f"{int(item.get('from', 0) * 100)}–"
                        f"{int(item.get('to', 0) * 100)}%",
                        _format_number(item.get("count")),
                    ]
                )
            dist_table = Table(dist_rows, colWidths=[80 * mm, 90 * mm])
            dist_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F5F0")),
                        ("FONTNAME", (0, 0), (-1, 0), font_bold),
                        ("FONTNAME", (0, 1), (-1, -1), font_regular),
                        ("FONTSIZE", (0, 0), (-1, -1), 9),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CCCCCC")),
                    ]
                )
            )
            story.append(dist_table)
    else:
        story.append(
            Paragraph(
                "Сохранённых прогнозов для этой модели нет. "
                "Выполните прогнозирование, чтобы включить его результаты в отчёт.",
                body_style,
            )
        )

    story.append(Spacer(1, 6))

    # ---------- Топ-5 признаков ----------
    if features:
        story.append(Paragraph("Конверсия по признакам (топ-5)", h2_style))

        feature_rows = [["Признак", "Тип", "Групп"]]

        for name, analysis in list(features.items())[:5]:
            if not isinstance(analysis, dict):
                continue
            count = 0
            if analysis.get("type") == "categorical":
                count = len(analysis.get("categories") or [])
            else:
                count = len(analysis.get("bins") or [])

            feature_rows.append(
                [
                    str(name),
                    "числовой" if analysis.get("type") == "numeric" else "категория",
                    _format_number(count),
                ]
            )

        if len(feature_rows) > 1:
            feature_table = Table(feature_rows, colWidths=[80 * mm, 45 * mm, 45 * mm])
            feature_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#19D3C5")),
                        ("FONTNAME", (0, 0), (-1, 0), font_bold),
                        ("FONTNAME", (0, 1), (-1, -1), font_regular),
                        ("FONTSIZE", (0, 0), (-1, -1), 9),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CCCCCC")),
                    ]
                )
            )
            story.append(feature_table)

    story.append(PageBreak())

    # ---------- Выводы ----------
    story.append(Paragraph("Автоматические выводы", h2_style))

    if insights:
        for index, text in enumerate(insights, start=1):
            story.append(
                Paragraph(f"<b>{index:02d}.</b> {text}", body_style)
            )
            story.append(Spacer(1, 4))
    else:
        story.append(
            Paragraph(
                "Недостаточно данных для формирования выводов.",
                body_style,
            )
        )

    # ---------- Прогнозы: профиль → вероятность → класс ----------
    if predictions_list:
        story.append(Spacer(1, 12))
        story.append(
            Paragraph("Результаты прогнозирования по профилям", h2_style)
        )
        story.append(
            Paragraph(
                "Для каждой записи показаны признаки профиля, "
                "прогнозная вероятность и класс.",
                body_style,
            )
        )
        story.append(Spacer(1, 6))

        # Стили для ячеек
        cell_style = ParagraphStyle(
            "Cell",
            parent=body_style,
            fontSize=8,
            leading=10,
            textColor=colors.HexColor("#222222"),
        )

        header_cell_style = ParagraphStyle(
            "HeaderCell",
            parent=cell_style,
            fontName=font_bold,
            fontSize=8.5,
            leading=11,
            textColor=colors.HexColor("#111111"),
        )

        def P(text: Any, style=cell_style) -> Paragraph:
            return Paragraph(str(text), style)

        headers = [
            P("#", header_cell_style),
            P("Дата", header_cell_style),
            P("Профиль", header_cell_style),
            P("Вероятность", header_cell_style),
            P("Класс", header_cell_style),
        ]
        rows = [headers]

        for index, item in enumerate(predictions_list, start=1):
            input_data = item.get("input_data") or {}

            profile_parts = []
            if isinstance(input_data, dict):
                for key, value in input_data.items():
                    if value is None or value == "":
                        continue
                    profile_parts.append(f"{key}={value}")

            profile_text = ", ".join(profile_parts) or "—"

            created_at = str(item.get("created_at", "—")).replace("T", " ")[:19]

            probability = _format_percent(item.get("probability"))
            prediction = item.get("prediction", "—")

            rows.append(
                [
                    P(index),
                    P(created_at),
                    P(profile_text),
                    P(probability),
                    P(prediction),
                ]
            )

        # Ширины под альбомную A4 (297mm) с полями 15mm с каждой стороны
        # Доступно: 297 - 30 = 267 mm. С запасом — 265 mm.
        col_widths = [
            12 * mm,  # #
            32 * mm,  # Дата
            165 * mm,  # Профиль
            28 * mm,  # Вероятность
            18 * mm,  # Класс
        ]  # = 255 mm

        table = Table(rows, colWidths=col_widths, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#19D3C5")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#111111")),
                    ("FONTNAME", (0, 0), (-1, 0), font_bold),
                    ("FONTNAME", (0, 1), (-1, -1), font_regular),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CCCCCC")),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F7F7F3")]),
                ]
            )
        )

        story.append(table)

    story.append(Spacer(1, 10))
    story.append(
        Paragraph(
            "Отчёт сформирован автоматически системой NAVUKOUKA.",
            small_style,
        )
    )

    doc.build(story)

    return buffer.getvalue()