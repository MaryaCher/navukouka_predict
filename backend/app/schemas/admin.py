from pydantic import BaseModel, Field
from typing import Literal, Any


class AdminUserItem(BaseModel):
    id: int
    username: str
    role: str
    is_active: bool


class AdminUserListResponse(BaseModel):
    items: list[AdminUserItem]
    total: int


class UpdateUserStatusRequest(BaseModel):
    is_active: bool


class UpdateUserRoleRequest(BaseModel):
    role: Literal["user", "admin"]

class AdminPredictionItem(BaseModel):
    id: int
    user_id: int
    username: str
    model_version: str | None
    model_version_id: int | None
    batch_id: int | None
    batch_total: int | None
    batch_successful: int | None
    batch_failed: int | None
    is_batch: bool
    created_at: str


class AdminPredictionListResponse(BaseModel):
    items: list[AdminPredictionItem]
    total: int

class AdminModelItem(BaseModel):
    id: int
    user_id: int | None
    username: str
    version: str
    target_column: str | None
    status: str
    metrics: dict[str, Any]
    created_at: str


class AdminModelListResponse(BaseModel):
    items: list[AdminModelItem]
    total: int