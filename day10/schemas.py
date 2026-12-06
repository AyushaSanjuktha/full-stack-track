
from datetime import date
from pydantic import BaseModel, ConfigDict, Field
class TaskCreate(BaseModel):
    title: str = Field(min_length=1)
    description: str = ""
    done: bool = False
    user_id: int
    due_date: date | None = None


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    done: bool
    user_id: int
    due_date: date | None


class UserCreate(BaseModel):
    username: str


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str