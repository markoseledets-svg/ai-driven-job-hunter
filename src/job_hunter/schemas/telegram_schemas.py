from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class TelegramCallbackAction(StrEnum):
    APPLY = "apply"
    SKIP = "skip"


class TelegramUser(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int


class TelegramChat(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int


class TelegramMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message_id: int
    chat: TelegramChat


class TelegramCallbackQuery(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str = Field(min_length=1, max_length=128)
    from_user: TelegramUser | None = Field(default=None, alias="from")
    message: TelegramMessage | None = None
    data: str | None = Field(default=None, max_length=256)


class TelegramUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    update_id: int
    callback_query: TelegramCallbackQuery | None = None


class WebhookAckResponse(BaseModel):
    ok: bool = True
