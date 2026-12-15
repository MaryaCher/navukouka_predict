from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, status, File, Form, UploadFile
from sqlalchemy import select, or_
from sqlalchemy.orm import Session, joinedload
from datetime import datetime
from app.schemas.training import ModelListItem, ModelListResponse
from app.core.dependencies import get_current_user
from app.core.security import hash_password, verify_password
from app.core.tokens import create_access_token
from app.db.database import get_db
from app.db.models import Role, User, PredictionHistory, ModelVersion
from app.schemas.training import TrainingResponse
from app.schemas.auth import (
    RegisterRequest,
    LoginRequest,
    UserResponse,
    TokenResponse,
)
from app.schemas.prediction import PredictionRequest, PredictionResponse
from app.services.ml_client import get_prediction
from app.services.training_client import train_model as call_training_service
from app.schemas.prediction import (
    PredictionRequest,
    PredictionResponse,
    PredictionHistoryItem,
    PredictionHistoryResponse,
    BatchPredictionResponse
)
from app.core.dependencies import (
    get_current_user,
    require_user,
    require_admin,
)
from fastapi import Query
from app.core.dependencies import require_admin
from app.schemas.admin import (
    AdminUserItem,
    AdminUserListResponse,
    UpdateUserStatusRequest,
    UpdateUserRoleRequest,
    AdminPredictionItem,
    AdminPredictionListResponse,
)
from app.schemas.admin import (
    AdminModelItem,
    AdminModelListResponse,
)

from io import BytesIO

import pandas as pd

from app.db.models import PredictionBatch
from app.services.batch_prediction_client import predict_batch

BASE_STORAGE_DIR = Path("storage")
MODEL_STORAGE_DIR = BASE_STORAGE_DIR / "models"

router = APIRouter()

@router.get("/health")
def health_check() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "Backend Service",
    }


@router.post(
    "/auth/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    data: RegisterRequest,
    db: Session = Depends(get_db),
) -> UserResponse:
    existing_user = db.scalar(
        select(User).where(User.username == data.username)
    )

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Это имя пользователя уже занято",
        )

    user_role = db.scalar(
        select(Role).where(Role.name == "user")
    )

    if user_role is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Роль user не найдена в базе данных",
        )

    user = User(
        username=data.username,
        password_hash=hash_password(data.password),
        role_id=user_role.id,
        is_active=True,
    )

    try:
        db.add(user)
        db.commit()
        db.refresh(user)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось зарегистрировать пользователя",
        )

    return UserResponse(
        id=user.id,
        username=user.username,
        role=user_role.name,
        is_active=user.is_active,
    )


@router.post(
    "/auth/login",
    response_model=TokenResponse,
)
def login(
    data: LoginRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    user = db.scalar(
        select(User)
        .options(joinedload(User.role))
        .where(User.username == data.username)
    )

    if user is None or not verify_password(
        data.password,
        user.password_hash,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверное имя пользователя или пароль",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Учётная запись заблокирована",
        )

    access_token = create_access_token(user.id)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
    )


@router.get(
    "/auth/me",
    response_model=UserResponse,
)
def read_current_user(
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    return UserResponse(
        id=current_user.id,
        username=current_user.username,
        role=current_user.role.name,
        is_active=current_user.is_active,
    )


@router.post("/predict", response_model=PredictionResponse)
async def predict(
    request: PredictionRequest,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> PredictionResponse:
    ml_model_id = None
    selected_model: ModelVersion | None = None

    if request.model_version_id is not None:
        selected_model = db.scalar(
            select(ModelVersion).where(
                ModelVersion.id == request.model_version_id,
                ModelVersion.user_id == current_user.id,
            )
        )

        if selected_model is None:
            raise HTTPException(404, "Модель не найдена или недоступна.")

        if selected_model.status != "ready":
            raise HTTPException(
                422,
                f"Модель не готова к прогнозированию (статус: {selected_model.status}).",
            )

        ml_model_id = selected_model.version

    try:
        result = await get_prediction(request.user_data, model_id=ml_model_id)
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error

    # Определяем, какая модель реально использовалась
    if selected_model is not None:
        actual_model_version_id = selected_model.id

        # Если ML вернул другую — это ошибка ML-сервиса
        ml_returned_id = result.get("model_id")
        if ml_returned_id is not None and str(ml_returned_id) != ml_model_id:
            raise HTTPException(
                502,
                "ML-сервис использовал не ту модель, что была выбрана.",
            )
    else:
        actual_model_version_id = None
        ml_returned_id = result.get("model_id")

        if ml_returned_id is not None:
            model_record = db.scalar(
                select(ModelVersion).where(
                    ModelVersion.version == str(ml_returned_id)
                )
            )
            if model_record is not None:
                actual_model_version_id = model_record.id

    history = PredictionHistory(
        user_id=current_user.id,
        model_version_id=actual_model_version_id,
        input_data=request.user_data,
        probability=float(result["probability"]),
        prediction=int(result["prediction"]),
    )

    try:
        db.add(history)
        db.commit()
    except Exception as error:
        db.rollback()
        raise HTTPException(500, "Не удалось сохранить историю прогноза") from error

    return PredictionResponse(
        probability=float(result["probability"]),
        probability_percent=float(result["probability_percent"]),
        prediction=int(result["prediction"]),
        threshold=float(result["threshold"]),
    )

@router.post("/models/train", response_model=TrainingResponse)
async def train_user_model(
    file: UploadFile = File(..., description="CSV-файл с историческими данными"),
    target_column: str = Form(..., description="Название целевой переменной"),
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    if not file.filename or Path(file.filename).suffix.lower() != ".csv":
        raise HTTPException(
            status_code=400,
            detail="Загрузите файл с расширением .csv.",
        )

    try:
        contents = await file.read(20 * 1024 * 1024 + 1)

        if len(contents) > 20 * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail="Размер CSV-файла не должен превышать 20 МБ.",
            )

        if not contents:
            raise HTTPException(
                status_code=422,
                detail="Загруженный файл пуст.",
            )

        result = await call_training_service(
            file_name=Path(file.filename).name,
            file_content=contents,
            target_column=target_column.strip(),
        )

    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    finally:
        await file.close()

    database_model_id = None

    if result.get("model_accepted"):
        model_id = str(result["model_id"])

        model_dir = MODEL_STORAGE_DIR / model_id
        dataset_path = model_dir / "training_data.csv"

        try:
            # Создаём папку конкретной модели.
            model_dir.mkdir(parents=True, exist_ok=True)

            # Сохраняем исходный CSV, на котором обучалась модель.
            dataset_path.write_bytes(contents)

            record = ModelVersion(
                version=model_id,
                metrics=result["metrics"],
                user_id=current_user.id,
                model_path=f"models/{model_id}/model.cbm",
                dataset_path=f"storage/models/{model_id}/training_data.csv",
                target_column=result["target_column"],
                status="ready",
            )

            db.add(record)
            db.commit()
            db.refresh(record)

            database_model_id = record.id

        except Exception as error:
            db.rollback()

            raise HTTPException(
                status_code=500,
                detail=(
                    "Модель обучена, но не удалось сохранить "
                    "обучающий датасет или сведения о модели."
                ),
            ) from error

    message = (
        "Модель обучена, прошла критерии качества и зарегистрирована в базе данных."
        if result.get("model_accepted")
        else (
            "Модель обучена, но не прошла установленные критерии качества. "
            "Она не сохранена и не зарегистрирована как готовая."
        )
    )

    return {
        **result,
        "database_model_id": database_model_id,
        "message": message,
    }


@router.get("/models", response_model=ModelListResponse)
def list_my_models(
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    records = (
        db.query(ModelVersion)
        .filter(ModelVersion.user_id == current_user.id)
        .order_by(ModelVersion.created_at.desc())
        .all()
    )

    items = [
        ModelListItem(
            id=record.id,
            version=record.version,
            metrics=record.metrics,
            target_column=record.target_column,
            status=record.status,
            created_at=record.created_at.isoformat(),
        )
        for record in records
    ]

    return ModelListResponse(items=items, total=len(items))


@router.get("/models/{model_db_id}/metrics")
def get_model_metrics(
    model_db_id: int,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    record = (
        db.query(ModelVersion)
        .filter(
            ModelVersion.id == model_db_id,
            ModelVersion.user_id == current_user.id,
        )
        .first()
    )

    if record is None:
        raise HTTPException(
            status_code=404,
            detail="Модель не найдена.",
        )

    return {
        "id": record.id,
        "version": record.version,
        "target_column": record.target_column,
        "status": record.status,
        "metrics": record.metrics,
        "created_at": record.created_at.isoformat(),
    }


@router.get("/predictions/history", response_model=PredictionHistoryResponse)
def get_prediction_history(
    limit: int = 50,
    offset: int = 0,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    if limit < 1 or limit > 100:
        raise HTTPException(
            status_code=422,
            detail="Параметр limit должен быть от 1 до 100.",
        )

    if offset < 0:
        raise HTTPException(
            status_code=422,
            detail="Параметр offset не может быть отрицательным.",
        )

    query = db.query(PredictionHistory).filter(
        PredictionHistory.user_id == current_user.id
    )

    total = query.count()

    records = (
        query.order_by(PredictionHistory.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    items = [
        PredictionHistoryItem(
            id=record.id,
            input_data=record.input_data,
            probability=record.probability,
            prediction=record.prediction,
            model_version_id=record.model_version_id,
            batch_id=record.batch_id,
            created_at=record.created_at.isoformat(),
        )
        for record in records
    ]

    return PredictionHistoryResponse(items=items, total=total)

@router.post("/predictions/batch", response_model=BatchPredictionResponse)
async def create_batch_prediction(
    file: UploadFile = File(...),
    requested_model_version_id: int | None = Form(
        default=None,
        alias="model_version_id",
    ),
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=400,
            detail="Загрузите файл с расширением .csv.",
        )

    # --- Проверка выбранной модели ДО обработки файла ---
    selected_model: ModelVersion | None = None
    ml_model_id: str | None = None

    if requested_model_version_id is not None:
        selected_model = db.scalar(
            select(ModelVersion).where(
                ModelVersion.id == requested_model_version_id,
                ModelVersion.user_id == current_user.id,
            )
        )

        if selected_model is None:
            raise HTTPException(
                status_code=404,
                detail="Модель не найдена или недоступна.",
            )

        if selected_model.status != "ready":
            raise HTTPException(
                status_code=422,
                detail=(
                    "Выбранная модель не готова к прогнозированию "
                    f"(статус: {selected_model.status})."
                ),
            )

        ml_model_id = selected_model.version

    try:
        contents = await file.read(20 * 1024 * 1024 + 1)

        if len(contents) > 20 * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail="Размер CSV-файла не должен превышать 20 МБ.",
            )

        if not contents:
            raise HTTPException(
                status_code=422,
                detail="Загруженный файл пуст.",
            )

        try:
            dataframe = pd.read_csv(
                BytesIO(contents),
                encoding="utf-8-sig",
            )
        except (
            UnicodeDecodeError,
            pd.errors.ParserError,
            pd.errors.EmptyDataError,
        ) as error:
            raise HTTPException(
                status_code=422,
                detail="Не удалось прочитать CSV-файл.",
            ) from error

        if dataframe.empty:
            raise HTTPException(
                status_code=422,
                detail="CSV-файл не содержит записей.",
            )

        if len(dataframe) > 1000:
            raise HTTPException(
                status_code=422,
                detail="За один запрос можно обработать не более 1000 записей.",
            )

        dataframe = dataframe.where(pd.notna(dataframe), None)

        records = dataframe.to_dict(orient="records")

        batch = PredictionBatch(
            user_id=current_user.id,
            status="processing",
            total_records=len(records),
            successful_records=0,
            failed_records=0,
        )

        db.add(batch)
        db.commit()
        db.refresh(batch)

        try:
            ml_result = await predict_batch(records, model_id=ml_model_id)
        except ValueError as error:
            batch.status = "failed"
            batch.failed_records = len(records)
            db.commit()

            raise HTTPException(
                status_code=422,
                detail=str(error),
            ) from error
        except RuntimeError as error:
            batch.status = "failed"
            batch.failed_records = len(records)
            db.commit()

            raise HTTPException(
                status_code=503,
                detail=str(error),
            ) from error

        results = ml_result.get("results", [])

        if len(results) != len(records):
            batch.status = "failed"
            batch.failed_records = len(records)
            db.commit()

            raise HTTPException(
                status_code=502,
                detail="ML-сервис вернул некорректное количество результатов.",
            )

        # --- Определяем, какая модель реально использовалась ---
        ml_model_ids = {
            str(result["model_id"])
            for result in results
            if result.get("model_id") is not None
        }

        if len(ml_model_ids) > 1:
            batch.status = "failed"
            batch.failed_records = len(records)
            db.commit()

            raise HTTPException(
                status_code=502,
                detail="ML-сервис использовал разные версии модели в одном пакете.",
            )

        # Если модель была выбрана пользователем — используем её.
        # Если нет — доверяем тому, что вернул ML-сервис.
        if selected_model is not None:
            actual_model_version_id: int | None = selected_model.id

            if ml_model_ids and ml_model_id not in ml_model_ids:
                batch.status = "failed"
                batch.failed_records = len(records)
                db.commit()

                raise HTTPException(
                    status_code=502,
                    detail="ML-сервис использовал не ту модель, что была выбрана.",
                )
        else:
            actual_model_version_id = None

            if ml_model_ids:
                ml_model_id_from_response = next(iter(ml_model_ids))

                model_record = db.scalar(
                    select(ModelVersion).where(
                        ModelVersion.version == ml_model_id_from_response
                    )
                )

                if model_record is not None:
                    actual_model_version_id = model_record.id

        batch.model_version_id = actual_model_version_id

        # Добавляем исходные данные CSV к каждому результату
        enriched_results = [
            {
                **result,
                "input_data": input_data,
            }
            for input_data, result in zip(records, results)
        ]

        history_records = [
            PredictionHistory(
                user_id=current_user.id,
                model_version_id=actual_model_version_id,
                batch_id=batch.id,
                input_data=input_data,
                probability=float(result["probability"]),
                prediction=int(result["prediction"]),
            )
            for input_data, result in zip(records, results)
        ]

        db.add_all(history_records)

        batch.status = "completed"
        batch.successful_records = len(history_records)
        batch.failed_records = 0

        db.commit()

        return BatchPredictionResponse(
            batch_id=batch.id,
            status=batch.status,
            total_records=batch.total_records,
            successful_records=batch.successful_records,
            failed_records=batch.failed_records,
            results=enriched_results,
        )

    except HTTPException:
        raise

    except Exception as error:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось выполнить массовое прогнозирование.",
        ) from error

    finally:
        await file.close()


@router.get(
    "/users",
    response_model=AdminUserListResponse,
)
def get_all_users(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
    search: str | None = Query(default=None),
    role: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    query = db.query(User).options(joinedload(User.role))

    # Поиск по имени пользователя
    if search:
        query = query.filter(
            User.username.ilike(f"%{search.strip()}%")
        )

    # Фильтр по роли
    if role:
        query = query.join(User.role).filter(Role.name == role)

    # Фильтр по статусу
    if is_active is not None:
        query = query.filter(User.is_active == is_active)

    total = query.count()

    users = (
        query
        .order_by(User.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    return AdminUserListResponse(
        items=[
            AdminUserItem(
                id=user.id,
                username=user.username,
                role=user.role.name if user.role else "unknown",
                is_active=user.is_active,
            )
            for user in users
        ],
        total=total,
    )

@router.get(
    "/users/{user_id}",
    response_model=AdminUserItem,
)
def get_user_by_id(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = (
        db.query(User)
        .options(joinedload(User.role))
        .filter(User.id == user_id)
        .first()
    )

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="Пользователь не найден.",
        )

    return AdminUserItem(
        id=user.id,
        username=user.username,
        role=user.role.name if user.role else "unknown",
        is_active=user.is_active,
    )

@router.patch(
    "/users/{user_id}/status",
    response_model=AdminUserItem,
)
def update_user_status(
    user_id: int,
    data: UpdateUserStatusRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = (
        db.query(User)
        .options(joinedload(User.role))
        .filter(User.id == user_id)
        .first()
    )

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="Пользователь не найден.",
        )

    # Администратор не может заблокировать сам себя
    if user.id == admin.id and not data.is_active:
        raise HTTPException(
            status_code=400,
            detail="Нельзя заблокировать собственную учётную запись.",
        )

    # Нельзя заблокировать последнего активного администратора
    if (
        not data.is_active
        and user.role
        and user.role.name == "admin"
    ):
        active_admins = (
            db.query(User)
            .join(User.role)
            .filter(
                Role.name == "admin",
                User.is_active.is_(True),
            )
            .count()
        )

        if active_admins <= 1:
            raise HTTPException(
                status_code=400,
                detail="Нельзя заблокировать последнего активного администратора.",
            )

    user.is_active = data.is_active

    db.commit()
    db.refresh(user)

    return AdminUserItem(
        id=user.id,
        username=user.username,
        role=user.role.name if user.role else "unknown",
        is_active=user.is_active,
    )

@router.patch(
    "/users/{user_id}/role",
    response_model=AdminUserItem,
)
def update_user_role(
    user_id: int,
    data: UpdateUserRoleRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = (
        db.query(User)
        .options(joinedload(User.role))
        .filter(User.id == user_id)
        .first()
    )

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="Пользователь не найден.",
        )

    new_role = db.query(Role).filter(
        Role.name == data.role
    ).first()

    if new_role is None:
        raise HTTPException(
            status_code=500,
            detail=f"Роль '{data.role}' не найдена в базе данных.",
        )

    # Администратор не может понизить собственную роль
    if user.id == admin.id and data.role != "admin":
        raise HTTPException(
            status_code=400,
            detail="Нельзя изменить собственную роль администратора.",
        )

    # Не позволяем убрать роль у последнего активного администратора
    if (
        user.role
        and user.role.name == "admin"
        and data.role != "admin"
        and user.is_active
    ):
        active_admins = (
            db.query(User)
            .join(User.role)
            .filter(
                Role.name == "admin",
                User.is_active.is_(True),
            )
            .count()
        )

        if active_admins <= 1:
            raise HTTPException(
                status_code=400,
                detail="Нельзя изменить роль последнего активного администратора.",
            )

    user.role_id = new_role.id

    db.commit()
    db.refresh(user)

    return AdminUserItem(
        id=user.id,
        username=user.username,
        role=user.role.name if user.role else "unknown",
        is_active=user.is_active,
    )

@router.delete(
    "/users/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_user(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = (
        db.query(User)
        .options(joinedload(User.role))
        .filter(User.id == user_id)
        .first()
    )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден.",
        )

    # Нельзя удалить себя
    if user.id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя удалить собственную учётную запись.",
        )

    # Нельзя удалить последнего активного админа
    if user.role and user.role.name == "admin" and user.is_active:
        active_admins = (
            db.query(User)
            .join(User.role)
            .filter(
                Role.name == "admin",
                User.is_active.is_(True),
            )
            .count()
        )

        if active_admins <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Нельзя удалить последнего активного администратора.",
            )

    try:
        # Удаляем связанные записи, чтобы не упасть на FOREIGN KEY
        db.query(PredictionHistory).filter(
            PredictionHistory.user_id == user.id
        ).delete(synchronize_session=False)

        db.query(PredictionBatch).filter(
            PredictionBatch.user_id == user.id
        ).delete(synchronize_session=False)

        db.query(ModelVersion).filter(
            ModelVersion.user_id == user.id
        ).delete(synchronize_session=False)

        db.delete(user)
        db.commit()

    except Exception as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось удалить пользователя.",
        ) from error

    return None

@router.get(
    "/admin/predictions",
    response_model=AdminPredictionListResponse,
)
def get_all_predictions(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """
    Журнал прогнозов всех пользователей.

    - Одиночный прогноз — одна строка (PredictionHistory с batch_id = NULL).
    - Пакетный прогноз — одна строка на весь пакет (PredictionBatch),
      без дробления на отдельные записи.
    """

    search_pattern = f"%{search.strip()}%" if search else None

    # ---------- Одиночные прогнозы ----------
    single_query = (
        db.query(PredictionHistory, User, ModelVersion)
        .join(User, PredictionHistory.user_id == User.id)
        .outerjoin(
            ModelVersion,
            PredictionHistory.model_version_id == ModelVersion.id,
        )
        .filter(PredictionHistory.batch_id.is_(None))
    )

    if search_pattern:
        single_query = single_query.filter(
            User.username.ilike(search_pattern)
        )

    single_rows = single_query.all()

    single_items = [
        {
            "kind": "single",
            "id": record.id,
            "user_id": user.id,
            "username": user.username,
            "model_version": model.version if model else None,
            "model_version_id": record.model_version_id,
            "batch_id": None,
            "batch_total": None,
            "batch_successful": None,
            "batch_failed": None,
            "is_batch": False,
            "created_at": record.created_at,
        }
        for record, user, model in single_rows
    ]

    # ---------- Пакетные прогнозы ----------
    batch_query = (
        db.query(PredictionBatch, User, ModelVersion)
        .join(User, PredictionBatch.user_id == User.id)
        .outerjoin(
            ModelVersion,
            PredictionBatch.model_version_id == ModelVersion.id,
        )
    )

    if search_pattern:
        batch_query = batch_query.filter(
            User.username.ilike(search_pattern)
        )

    batch_rows = batch_query.all()

    batch_items = [
        {
            "kind": "batch",
            "id": batch.id,
            "user_id": user.id,
            "username": user.username,
            "model_version": model.version if model else None,
            "model_version_id": batch.model_version_id,
            "batch_id": batch.id,
            "batch_total": batch.total_records,
            "batch_successful": batch.successful_records,
            "batch_failed": batch.failed_records,
            "is_batch": True,
            "created_at": batch.created_at,
        }
        for batch, user, model in batch_rows
    ]

    # ---------- Объединяем, сортируем по дате, пагинируем ----------
    combined = single_items + batch_items
    combined.sort(key=lambda item: item["created_at"], reverse=True)

    total = len(combined)
    page = combined[offset: offset + limit]

    items = [
        AdminPredictionItem(
            id=item["id"],
            user_id=item["user_id"],
            username=item["username"],
            model_version=item["model_version"],
            model_version_id=item["model_version_id"],
            batch_id=item["batch_id"],
            batch_total=item["batch_total"],
            batch_successful=item["batch_successful"],
            batch_failed=item["batch_failed"],
            is_batch=item["is_batch"],
            created_at=item["created_at"].isoformat(),
        )
        for item in page
    ]

    return AdminPredictionListResponse(items=items, total=total)



@router.get(
    "/admin/models",
    response_model=AdminModelListResponse,
)
def get_all_models(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
    search: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """
    Список всех обученных моделей системы.

    Возвращает: пользователя-владельца, версию, целевую переменную,
    статус, метрики качества и дату создания.
    """

    query = (
        db.query(ModelVersion, User)
        .outerjoin(User, ModelVersion.user_id == User.id)
    )

    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                User.username.ilike(pattern),
                ModelVersion.version.ilike(pattern),
                ModelVersion.target_column.ilike(pattern),
            )
        )

    if status_filter:
        query = query.filter(ModelVersion.status == status_filter)

    total = query.count()

    rows = (
        query
        .order_by(ModelVersion.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    items = [
        AdminModelItem(
            id=model.id,
            user_id=user.id if user else None,
            username=user.username if user else "—",
            version=model.version,
            target_column=model.target_column,
            status=model.status,
            metrics=model.metrics or {},
            created_at=model.created_at.isoformat(),
        )
        for model, user in rows
    ]

    return AdminModelListResponse(items=items, total=total)