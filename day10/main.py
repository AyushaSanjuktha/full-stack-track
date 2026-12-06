from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()

tasks = {}
task_id_counter = 1


class Task(BaseModel):
    title: str = Field(min_length=1)
    description: str = ""
    done: bool = False


@app.post("/tasks")
def create_task(task: Task):
    global task_id_counter

    task_id = task_id_counter
    tasks[task_id] = task
    task_id_counter += 1

    return {"task_id": task_id, **task.model_dump()}


@app.get("/tasks")
def get_tasks(done: bool | None = None, limit: int = 10):
    result = []

    for task_id, task in tasks.items():
        if done is None or task.done == done:
            result.append({"task_id": task_id, **task.model_dump()})

    return result[:limit]


@app.get("/tasks/{task_id}")
def get_task(task_id: int):
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")

    return {"task_id": task_id, **tasks[task_id].model_dump()}


@app.put("/tasks/{task_id}")
def update_task(task_id: int, task: Task):
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")

    tasks[task_id] = task
    return {"task_id": task_id, **task.model_dump()}


@app.delete("/tasks/{task_id}")
def delete_task(task_id: int):
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")

    del tasks[task_id]

    return {"message": "Task deleted successfully"}