from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TicketStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


class TicketPriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


def _validate_email(value: str) -> str:
    # Minimal dependency-free email validation: requires one "@" with non-empty
    # local and domain parts, and a dot in the domain.
    if " " in value or value.count("@") != 1:
        raise ValueError("value is not a valid email address")
    local, domain = value.split("@")
    if not local or not domain or "." not in domain:
        raise ValueError("value is not a valid email address")
    if domain.startswith(".") or domain.endswith("."):
        raise ValueError("value is not a valid email address")
    return value


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=320)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _validate_email(value)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str


class TicketCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str
    priority: TicketPriority = TicketPriority.MEDIUM
    user_id: int = Field(ge=1)
    assignee_id: int | None = Field(default=None, ge=1)


class TicketUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: TicketStatus | None = None
    priority: TicketPriority | None = None
    assignee_id: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def ensure_at_least_one_field(self) -> "TicketUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        return self


class TicketRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    priority: TicketPriority
    user_id: int
    assignee_id: int | None
    status: TicketStatus


class TicketList(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[TicketRead]


class CommentCreate(BaseModel):
    user_id: int = Field(ge=1)
    body: str = Field(min_length=1, max_length=2000)


class CommentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    body: str


class ProblemDetails(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str
