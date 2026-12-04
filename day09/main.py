from fastapi import FastAPI

app = FastAPI()

ITEMS = [
    {"id": 1, "name": "Laptop"},
    {"id": 2, "name": "Mouse"},
    {"id": 3, "name": "Keyboard"}
]


@app.get("/items")
def list_items() -> list[dict]:
    return ITEMS