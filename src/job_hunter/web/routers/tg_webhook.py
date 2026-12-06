from fastapi import APIRouter

from job_hunter.schemas.telegram_schemas import TelegramUpdate, WebhookAckResponse
from job_hunter.web.dependencies import TelegramWebhookServiceDep, VerifyTelegramWebhookDep

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


@router.post("/telegram", response_model=WebhookAckResponse, status_code=200)
async def telegram_webhook(
    update: TelegramUpdate,
    service: TelegramWebhookServiceDep,
    _: VerifyTelegramWebhookDep,
) -> WebhookAckResponse:
    await service.handle_update(update)
    return WebhookAckResponse(ok=True)
