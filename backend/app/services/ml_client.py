import httpx

from app.core.config import settings


async def get_prediction(features: dict, model_id: str | None = None) -> dict:
    url = f"{settings.ml_service_url.rstrip('/')}/api/predict"

    payload = {"user_data": features}
    if model_id is not None:
        payload["model_id"] = model_id

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
            return response.json()

    except httpx.HTTPStatusError as exc:
        raise RuntimeError(
            f"ML-сервис вернул HTTP {exc.response.status_code}"
        ) from exc

    except httpx.RequestError as exc:
        raise RuntimeError(
            "Не удалось подключиться к ML-сервису"
        ) from exc