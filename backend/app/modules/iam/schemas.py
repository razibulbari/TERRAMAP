"""Authentication request and response models."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def _looks_like_email(cls, value: str) -> str:
        candidate = value.strip().lower()
        if "@" not in candidate or candidate.startswith("@") or candidate.endswith("@"):
            raise ValueError("must be an email address")
        return candidate


class ActorOut(BaseModel):
    id: str
    email: str
    roles: list[str]
    is_service: bool = False


class SessionOut(BaseModel):
    actor: ActorOut
    expires_at: datetime
