from pydantic import BaseModel, Field


class BaseAuthModel(BaseModel):
    admin_username: str = Field(min_length=1, max_length=64)
    admin_password: str = Field(min_length=8, max_length=128)


class AuthStatusResponse(BaseModel):
    authenticated: bool
