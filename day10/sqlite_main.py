from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
import logging

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from day10.database import engine, Base, get_db
from day10.models import User, Task
from day10.schemas import (
    TaskCreate, TaskResponse,
    UserCreate, UserResponse
)

Base.metadata.create_all(bind=engine)

app = FastAPI()
class TaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    done: bool | None = None
class TaskNotFound(Exception):
    def __init__(self, task_id: int):
        self.task_id = task_id
logger = logging.getLogger(__name__)


@app.exception_handler(TaskNotFound)
async def task_not_found_handler(request: Request, exc: TaskNotFound):
    return JSONResponse(
        status_code=404,
        media_type="application/problem+json",
        content={
            "type": "https://example.com/problems/task-not-found",
            "title": "Task not found",
            "status": 404,
            "detail": f"Task {exc.task_id} does not exist.",
            "instance": request.url.path
        }
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    errors = []

    for error in exc.errors():
        errors.append({
            "field": ".".join(str(item) for item in error["loc"]),
            "message": error["msg"]
        })

    return JSONResponse(
        status_code=422,
        media_type="application/problem+json",
        content={
            "type": "https://example.com/problems/validation-error",
            "title": "Validation failed",
            "status": 422,
            "errors": errors,
            "instance": request.url.path
        }
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception):
    logger.exception("Unexpected error while processing request")

    return JSONResponse(
        status_code=500,
        media_type="application/problem+json",
        content={
            "type": "https://example.com/problems/internal-error",
            "title": "Internal server error",
            "status": 500,
            "detail": "Something went wrong. Please try again later.",
            "instance": request.url.path
        }
    )

@app.get("/test-error")
def test_error():
    raise RuntimeError("This is a test error")

@app.post("/users", response_model=UserResponse)
def create_user(user: UserCreate, db: Session = Depends(get_db)):
    new_user = User(username=user.username)
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user


@app.get("/users", response_model=list[UserResponse])
def get_users(db: Session = Depends(get_db)):
    return db.query(User).all()


@app.post("/tasks", response_model=TaskResponse)
def create_task(task: TaskCreate, db: Session = Depends(get_db)):
    user = db.get(User, task.user_id)

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    new_task = Task(**task.model_dump())
    db.add(new_task)
    db.commit()
    db.refresh(new_task)
    return new_task


@app.get("/tasks", response_model=list[TaskResponse])
def get_tasks(db: Session = Depends(get_db)):
    return db.query(Task).all()


@app.get("/tasks/{task_id}", response_model=TaskResponse)
def get_task(task_id: int, db: Session = Depends(get_db)):
    task = db.get(Task, task_id)

    if not task:
        raise TaskNotFound(task_id)

    return task


@app.put("/tasks/{task_id}", response_model=TaskResponse)
def update_task(task_id: int, updated_task: TaskCreate, db: Session = Depends(get_db)):
    task = db.get(Task, task_id)

    if not task:
        raise TaskNotFound(task_id)

    for key, value in updated_task.model_dump().items():
        setattr(task, key, value)

    db.commit()
    db.refresh(task)
    return task

@app.patch("/tasks/{task_id}", response_model=TaskResponse)
def patch_task(
    task_id: int,
    updated_task: TaskUpdate,
    db: Session = Depends(get_db)
):
    task = db.get(Task, task_id)

    if not task:
        raise TaskNotFound(task_id)

    for key, value in updated_task.model_dump(exclude_unset=True).items():
        setattr(task, key, value)

    db.commit()
    db.refresh(task)

    return task

@app.delete("/tasks/{task_id}")
def delete_task(task_id: int, db: Session = Depends(get_db)):
    task = db.get(Task, task_id)

    if not task:
        raise TaskNotFound(task_id)

    db.delete(task)
    db.commit()

    return {"message": "Task deleted successfully"}