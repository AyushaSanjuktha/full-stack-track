from fastapi import FastAPI

from config import Settings
from utils import make_response

settings = Settings()

app = FastAPI(title=settings.app_name)

ITEMS = [
    {"id": 1, "name": "Laptop"},
    {"id": 2, "name": "Mouse"},
    {"id": 3, "name": "Keyboard"}
]


@app.get("/items")
def list_items() -> list[dict]:
    return ITEMS


@app.get("/health")
def health() -> dict[str, object]:
    return make_response(data={"status": "ok"}, message="ok")