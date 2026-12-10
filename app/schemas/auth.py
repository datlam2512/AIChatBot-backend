
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(
        min_length=8,
        max_length=128,
    )


class UserResponse(BaseModel):
    id: int
    email: EmailStr


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=1, max_length=256)
    new_password: str = Field(
        min_length=8,
        max_length=128,
    )


class VerifyResetTokenRequest(BaseModel):
    token: str = Field(min_length=1, max_length=256)


class VerifyResetTokenResponse(BaseModel):
    valid: bool
    expires_at: datetime


class MessageResponse(BaseModel):
    message: str
