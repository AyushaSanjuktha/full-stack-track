from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class NotFoundError(Exception):
    def __init__(self, detail: str) -> None:
        self.detail = detail


class ConflictError(Exception):
    def __init__(self, detail: str) -> None:
        self.detail = detail


class InvalidTransitionError(Exception):
    def __init__(self, detail: str) -> None:
        self.detail = detail


def problem_response(
    *,
    status: int,
    title: str,
    detail: str,
    request: Request,
    problem_type: str = "about:blank",
) -> JSONResponse:
    content: dict[str, Any] = {
        "type": problem_type,
        "title": title,
        "status": status,
        "detail": detail,
        "instance": request.url.path,
    }
    return JSONResponse(status_code=status, content=content, media_type="application/problem+json")


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(NotFoundError)
    async def not_found_handler(request: Request, exc: NotFoundError) -> JSONResponse:
        return problem_response(
            status=404,
            title="Not Found",
            detail=exc.detail,
            request=request,
        )

    @app.exception_handler(ConflictError)
    async def conflict_handler(request: Request, exc: ConflictError) -> JSONResponse:
        return problem_response(
            status=409,
            title="Conflict",
            detail=exc.detail,
            request=request,
        )

    @app.exception_handler(InvalidTransitionError)
    async def invalid_transition_handler(
        request: Request, exc: InvalidTransitionError
    ) -> JSONResponse:
        return problem_response(
            status=409,
            title="Conflict",
            detail=exc.detail,
            request=request,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        messages: list[str] = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error.get("loc", []))
            message = error.get("msg", "Invalid value")
            if location:
                messages.append(f"{location}: {message}")
            else:
                messages.append(message)
        detail = "; ".join(messages) if messages else "Validation error"
        return problem_response(
            status=422,
            title="Validation Error",
            detail=detail,
            request=request,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "HTTP error"
        title = "Error"
        if exc.status_code == 404:
            title = "Not Found"
        elif exc.status_code == 409:
            title = "Conflict"
        elif exc.status_code == 422:
            title = "Validation Error"
        return problem_response(
            status=exc.status_code,
            title=title,
            detail=detail,
            request=request,
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, _exc: Exception) -> JSONResponse:
        return problem_response(
            status=500,
            title="Internal Server Error",
            detail="An unexpected error occurred.",
            request=request,
        )
