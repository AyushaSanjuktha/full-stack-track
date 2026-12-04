from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_get_items_returns_json_list():
    response = client.get("/items")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert len(response.json()) == 3
    assert response.json()[0]["name"] == "Laptop"