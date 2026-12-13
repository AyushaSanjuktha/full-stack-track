import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from google.genai import errors
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from ticket_api import embeddings, llm
from ticket_api.backfill_embeddings import backfill_resolved_embeddings
from ticket_api.db import Base
from ticket_api.models import Ticket, TicketEmbedding, User
from ticket_api.sla import to_naive_utc, utc_now


class FakeEmbedding:
    def __init__(self, values: list[float]) -> None:
        self.values = values


class FakeEmbeddingResponse:
    def __init__(self, values: list[FakeEmbedding]) -> None:
        self.embeddings = values


class FakeModels:
    def __init__(
        self,
        response: FakeEmbeddingResponse | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def embed_content(self, **kwargs: Any) -> FakeEmbeddingResponse:
        self.calls.append(kwargs)

        if self.error is not None:
            raise self.error

        assert self.response is not None
        return self.response


class FakeClient:
    def __init__(
        self,
        response: FakeEmbeddingResponse | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.models = FakeModels(response=response, error=error)
        self.closed = False

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *_args: object) -> bool:
        self.closed = True
        return False


@pytest.fixture(autouse=True)
def gemini_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.delenv("GEMINI_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_EMBEDDING_DIMENSIONS", raising=False)
    monkeypatch.delenv("GEMINI_TIMEOUT_MS", raising=False)


@pytest.fixture
def session(tmp_path: Path) -> Session:
    db_path = tmp_path / "embeddings.db"
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    with TestingSessionLocal() as db:
        yield db

    engine.dispose()


@pytest.fixture
def user(session: Session) -> User:
    record = User(
        name="Test User",
        email="test@example.com",
        role="employee",
    )
    session.add(record)
    session.flush()
    return record


def _make_ticket(
    session: Session,
    user: User,
    *,
    title: str = "VPN authentication failure",
    description: str = "Cannot connect after resetting the password.",
    status: str = "resolved",
) -> Ticket:
    now = to_naive_utc(utc_now())
    ticket = Ticket(
        title=title,
        description=description,
        status=status,
        priority="medium",
        category="network",
        created_at=now,
        due_at=now + timedelta(hours=4),
        user_id=user.id,
    )
    session.add(ticket)
    session.commit()
    return ticket


def _patch_client(
    monkeypatch: pytest.MonkeyPatch,
    client: FakeClient,
) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def fake_create_client(api_key: str, timeout_ms: int) -> FakeClient:
        captured["api_key"] = api_key
        captured["timeout_ms"] = timeout_ms
        return client

    monkeypatch.setattr(llm, "_create_client", fake_create_client)
    return captured


def _fake_embed_texts(
    monkeypatch: pytest.MonkeyPatch,
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake(
        texts: list[str],
        *,
        model: str | None = None,
        dimensions: int | None = None,
    ) -> list[list[float]]:
        calls.append(
            {"texts": list(texts), "model": model, "dimensions": dimensions}
        )
        size = dimensions or embeddings.DEFAULT_EMBEDDING_DIMENSIONS
        return [[0.1] * size for _ in texts]

    monkeypatch.setattr(embeddings, "embed_texts", fake)
    return calls


def test_build_ticket_text_masks_email_and_phone() -> None:
    text = embeddings.build_ticket_text(
        "Login fails for ayusha@example.com",
        "Call 9876543210 or +1 415 555 2671.",
    )

    assert "[EMAIL]" in text
    assert "ayusha@example.com" not in text
    assert "[PHONE]" in text
    assert "9876543210" not in text
    assert "+1 415 555 2671" not in text


def test_build_ticket_text_requires_non_empty_values() -> None:
    with pytest.raises(ValueError, match="title"):
        embeddings.build_ticket_text("   ", "description")

    with pytest.raises(ValueError, match="description"):
        embeddings.build_ticket_text("title", "   ")


def test_content_hash_is_stable_and_text_sensitive() -> None:
    first = embeddings.content_hash("same text")
    second = embeddings.content_hash("same text")
    different = embeddings.content_hash("different text")

    assert first == second
    assert first != different
    assert len(first) == 64
    assert all(character in "0123456789abcdef" for character in first)


def test_embedding_model_and_dimensions_defaults() -> None:
    assert embeddings.embedding_model_name() == "gemini-embedding-001"
    assert embeddings.embedding_dimensions() == 768


def test_embedding_environment_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", "custom-embedding-model")
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSIONS", "512")

    assert embeddings.embedding_model_name() == "custom-embedding-model"
    assert embeddings.embedding_dimensions() == 512


@pytest.mark.parametrize("value", ["0", "-1", "not-a-number"])
def test_invalid_embedding_dimensions_raise_config_error(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSIONS", value)

    with pytest.raises(llm.LLMConfigError, match="GEMINI_EMBEDDING_DIMENSIONS"):
        embeddings.embedding_dimensions()


def test_embed_texts_uses_semantic_similarity_and_expected_dimensions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vector = [0.01] * embeddings.DEFAULT_EMBEDDING_DIMENSIONS
    client = FakeClient(
        response=FakeEmbeddingResponse([FakeEmbedding(vector)])
    )
    captured = _patch_client(monkeypatch, client)

    result = embeddings.embed_texts(["hello world"])

    assert len(result) == 1
    assert len(result[0]) == embeddings.DEFAULT_EMBEDDING_DIMENSIONS
    assert result[0] == vector
    assert captured["api_key"] == "test-api-key"
    assert client.closed is True
    assert len(client.models.calls) == 1

    call = client.models.calls[0]
    assert call["model"] == embeddings.DEFAULT_EMBEDDING_MODEL
    assert call["contents"] == ["hello world"]
    assert call["config"].task_type == "SEMANTIC_SIMILARITY"
    assert (
        call["config"].output_dimensionality
        == embeddings.DEFAULT_EMBEDDING_DIMENSIONS
    )


def test_embed_texts_honors_environment_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", "custom-embedding-model")
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSIONS", "512")
    vector = [0.02] * 512
    client = FakeClient(
        response=FakeEmbeddingResponse([FakeEmbedding(vector)])
    )
    _patch_client(monkeypatch, client)

    result = embeddings.embed_texts(["hello world"])

    assert len(result[0]) == 512
    call = client.models.calls[0]
    assert call["model"] == "custom-embedding-model"
    assert call["config"].output_dimensionality == 512


def test_embed_texts_rejects_wrong_dimensions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        response=FakeEmbeddingResponse([FakeEmbedding([0.1, 0.2])])
    )
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMAPIError, match="768 dimensions"):
        embeddings.embed_texts(["hello world"])


def test_embed_texts_rejects_empty_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(response=FakeEmbeddingResponse([]))
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMAPIError, match="no embeddings"):
        embeddings.embed_texts(["hello world"])


def test_embed_texts_returns_empty_without_calling_gemini(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def unexpected_client(_api_key: str, _timeout_ms: int) -> None:
        pytest.fail("Gemini must not be called for an empty input list.")

    monkeypatch.setattr(llm, "_create_client", unexpected_client)

    assert embeddings.embed_texts([]) == []


def test_embed_texts_requires_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def unexpected_client(_api_key: str, _timeout_ms: int) -> None:
        pytest.fail("Gemini must not be called without an API key.")

    monkeypatch.setattr(llm, "_create_client", unexpected_client)

    with pytest.raises(llm.LLMConfigError, match="GEMINI_API_KEY"):
        embeddings.embed_texts(["hello world"])


def test_embed_texts_async_runs_through_threadpool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_embed(
        texts: list[str],
        *,
        model: str | None = None,
        dimensions: int | None = None,
    ) -> list[list[float]]:
        return [[float(index + 1), 2.0] for index, _ in enumerate(texts)]

    monkeypatch.setattr(embeddings, "embed_texts", fake_embed)

    async def run() -> list[list[float]]:
        return await embeddings.embed_texts_async(["first", "second"])

    assert asyncio.run(run()) == [[1.0, 2.0], [2.0, 2.0]]


def test_embed_texts_maps_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = errors.ClientError(
        429,
        {"error": {"code": 429, "message": "Quota exceeded"}},
    )
    _patch_client(monkeypatch, FakeClient(error=error))

    with pytest.raises(llm.LLMRateLimitError, match="rate limit"):
        embeddings.embed_texts(["hello world"])


def test_embed_texts_maps_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_client(monkeypatch, FakeClient(error=TimeoutError("timed out")))

    with pytest.raises(llm.LLMTimeoutError, match="timed out"):
        embeddings.embed_texts(["hello world"])


def test_embed_texts_maps_other_api_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = errors.ServerError(
        503,
        {"error": {"code": 503, "message": "Service unavailable"}},
    )
    _patch_client(monkeypatch, FakeClient(error=error))

    with pytest.raises(llm.LLMAPIError, match="503"):
        embeddings.embed_texts(["hello world"])


def test_embed_texts_maps_network_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_client(
        monkeypatch,
        FakeClient(error=httpx.ConnectError("connection refused")),
    )

    with pytest.raises(llm.LLMAPIError, match="Could not reach"):
        embeddings.embed_texts(["hello world"])


def test_cosine_similarity_vectors() -> None:
    assert embeddings.cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert embeddings.cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert embeddings.cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0
    assert embeddings.cosine_similarity([-1.0, 0.0], [1.0, 0.0]) == -1.0


def test_cosine_similarity_requires_matching_dimensions() -> None:
    with pytest.raises(ValueError, match="same dimensions"):
        embeddings.cosine_similarity([1.0, 0.0], [1.0, 0.0, 0.0])


def test_embedding_serialization_round_trip() -> None:
    serialized = embeddings.serialize_embedding([0.123456789, -1.5])
    parsed = embeddings.parse_embedding(serialized)

    assert serialized == "[0.123457,-1.5]"
    assert parsed == (0.123457, -1.5)


def test_ensure_embedding_masks_text_and_reuses_cache(
    session: Session,
    user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticket = _make_ticket(
        session,
        user,
        title="Login fails for ayusha@example.com",
        description="Call 9876543210 for help.",
    )
    calls = _fake_embed_texts(monkeypatch)

    first = embeddings.ensure_embedding(session, ticket)
    second = embeddings.ensure_embedding(session, ticket)

    assert first.reused is False
    assert second.reused is True
    assert len(first.embedding) == embeddings.DEFAULT_EMBEDDING_DIMENSIONS
    assert len(calls) == 1
    assert "[EMAIL]" in calls[0]["texts"][0]
    assert "ayusha@example.com" not in calls[0]["texts"][0]
    assert "[PHONE]" in calls[0]["texts"][0]
    assert "9876543210" not in calls[0]["texts"][0]

    row = session.scalar(
        select(TicketEmbedding).where(
            TicketEmbedding.ticket_id == ticket.id
        )
    )
    assert row is not None
    assert row.dimensions == embeddings.DEFAULT_EMBEDDING_DIMENSIONS
    assert row.content_hash == first.content_hash


def test_ensure_embedding_refreshes_stale_model(
    session: Session,
    user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticket = _make_ticket(session, user)
    calls = _fake_embed_texts(monkeypatch)
    embeddings.ensure_embedding(session, ticket)

    row = session.scalar(select(TicketEmbedding))
    assert row is not None
    row.model = "old-embedding-model"
    session.commit()

    refreshed = embeddings.ensure_embedding(session, ticket)

    assert refreshed.reused is False
    assert len(calls) == 2
    assert row.model == embeddings.DEFAULT_EMBEDDING_MODEL


def test_ensure_embedding_refreshes_stale_dimensions(
    session: Session,
    user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticket = _make_ticket(session, user)
    calls = _fake_embed_texts(monkeypatch)
    embeddings.ensure_embedding(session, ticket)

    row = session.scalar(select(TicketEmbedding))
    assert row is not None
    row.dimensions = 512
    session.commit()

    refreshed = embeddings.ensure_embedding(session, ticket)

    assert refreshed.reused is False
    assert len(calls) == 2
    assert row.dimensions == embeddings.DEFAULT_EMBEDDING_DIMENSIONS


def test_ensure_embedding_refreshes_stale_content_hash(
    session: Session,
    user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticket = _make_ticket(session, user)
    calls = _fake_embed_texts(monkeypatch)
    embeddings.ensure_embedding(session, ticket)

    ticket.description = "A different description after an edit."
    session.commit()

    refreshed = embeddings.ensure_embedding(session, ticket)

    assert refreshed.reused is False
    assert len(calls) == 2


def test_backfill_embeds_only_resolved_and_is_idempotent(
    session: Session,
    user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved_one = _make_ticket(
        session,
        user,
        title="Resolved one",
        status="resolved",
    )
    resolved_two = _make_ticket(
        session,
        user,
        title="Resolved two",
        status="resolved",
    )
    open_ticket = _make_ticket(
        session,
        user,
        title="Open ticket",
        status="open",
    )
    calls = _fake_embed_texts(monkeypatch)

    first = backfill_resolved_embeddings(session)
    second = backfill_resolved_embeddings(session)

    assert first.scanned == 2
    assert first.embedded == 2
    assert first.reused == 0
    assert first.failed == 0
    assert second.scanned == 2
    assert second.embedded == 0
    assert second.reused == 2
    assert len(calls) == 2

    rows = list(session.scalars(select(TicketEmbedding)))
    assert {row.ticket_id for row in rows} == {
        resolved_one.id,
        resolved_two.id,
    }
    assert open_ticket.id not in {row.ticket_id for row in rows}
