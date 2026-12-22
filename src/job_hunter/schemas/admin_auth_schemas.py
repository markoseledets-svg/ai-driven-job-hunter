from pydantic import BaseModel, Field, field_validator


class BaseAuthModel(BaseModel):
    admin_username: str = Field(min_length=1, max_length=64)
    admin_password: str = Field(min_length=8, max_length=128)


class AuthStatusResponse(BaseModel):
    authenticated: bool


class LoginResponse(BaseModel):
    otp_required: bool = True


class OtpModel(BaseModel):
    otp: str = Field(pattern=r"^\d{6}$")

    @field_validator("otp", mode="before")
    @classmethod
    def _normalize_otp(cls, value: object) -> object:
        if isinstance(value, str):
            if len(value) > 32:
                raise ValueError("OTP input is too long")
            return value.strip().replace(" ", "")
        return value
