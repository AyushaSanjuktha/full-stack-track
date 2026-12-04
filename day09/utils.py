def make_response(data: object, message: str) -> dict[str, object]:
    return {"message": message, "data": data}
