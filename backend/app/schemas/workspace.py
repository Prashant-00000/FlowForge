from datetime import datetime
from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.schemas.auth import StrictRequest


class Role(str, Enum):
    OWNER = "owner"
    ADMINISTRATOR = "administrator"
    EDITOR = "editor"
    OPERATOR = "operator"
    VIEWER = "viewer"


class WorkspaceCreate(StrictRequest):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Workspace name cannot be blank")
        return value


class WorkspaceUpdate(StrictRequest):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Workspace name cannot be blank")
        return value


class WorkspaceResponse(BaseModel):
    id: UUID
    name: str
    slug: str
    role: Role
    created_at: datetime


class InvitationCreate(StrictRequest):
    email: EmailStr
    role: Role = Role.VIEWER

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class InvitationAccept(StrictRequest):
    token: str = Field(min_length=32, max_length=256)


class InvitationResponse(BaseModel):
    id: UUID
    workspace_id: UUID
    email: EmailStr
    role: Role
    expires_at: datetime
    delivery_status: Literal["sent"]


class MemberRoleUpdate(StrictRequest):
    role: Role


class MemberResponse(BaseModel):
    member_id: UUID
    user_id: UUID
    email: EmailStr
    full_name: str
    role: Role
    joined_at: datetime


class WorkspaceDetailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    role: Role
    created_at: datetime
    archived_at: datetime | None
