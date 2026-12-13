"""Gemini embeddings and SQLite cache helpers for similar-ticket search.

The module is intentionally independent of the HTTP layer. It exposes pure
helpers (text building, hashing, vector validation, cosine similarity), a
synchronous Gemini embedding call, an async wrapper for request handlers, and
sync cache helpers used by the resolved-ticket backfill.
"""

import hashlib
import json
import math
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import NoReturn

from fastapi.concurrency import run_in_threadpool
from google.genai import errors, types
from sqlalchemy import Select, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ticket_api import llm, pii
from ticket_api.models import Ticket, TicketEmbedding, User
from ticket_api.schemas import TicketStatus
from ticket_api.sla import to_naive_utc, utc_now


DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
DEFAULT_EMBEDDING_DIMENSIONS = 768
EMBEDDING_TASK_TYPE = "SEMANTIC_SIMILARITY"
EMBEDDING_PRECISION = 6
MAX_EMBED_BATCH = 16


@dataclass(frozen=True)
class EmbeddingResult:
    """Outcome of ensuring a ticket has a current cached embedding."""

    ticket_id: int
    embedding: tuple[float, ...]
    model: str
    dimensions: int
    content_hash: str
    reused: bool


@dataclass(frozen=True)
class SimilarTicket:
    """A resolved ticket and its similarity to the source ticket."""

    id: int
    title: str
    description: str
    status: str
    category: str
    priority: str
    similarity: float


@dataclass(frozen=True)
class SimilarTicketsResult:
    """Ranked similar-ticket result for one source ticket."""

    ticket_id: int
    model: str
    dimensions: int
    limit: int
    items: tuple[SimilarTicket, ...]


@dataclass(frozen=True)
class _TicketSummary:
    """Primitive ticket fields safe to use after the session commits."""

    id: int
    title: str
    description: str
    status: str
    category: str
    priority: str


def embedding_model_name() -> str:
    """Return the configured Gemini embedding model."""
    return (
        os.getenv("GEMINI_EMBEDDING_MODEL", "").strip()
        or DEFAULT_EMBEDDING_MODEL
    )


def embedding_dimensions() -> int:
    """Return the configured embedding dimensions."""
    raw_value = os.getenv("GEMINI_EMBEDDING_DIMENSIONS", "").strip()

    if not raw_value:
        return DEFAULT_EMBEDDING_DIMENSIONS

    try:
        dimensions = int(raw_value)
    except ValueError as exc:
        raise llm.LLMConfigError(
            "GEMINI_EMBEDDING_DIMENSIONS must be a positive integer."
        ) from exc

    if dimensions <= 0:
        raise llm.LLMConfigError(
            "GEMINI_EMBEDDING_DIMENSIONS must be a positive integer."
        )

    return dimensions


def build_ticket_text(title: str, description: str) -> str:
    """Build the masked text embedded for a ticket."""
    if not title or not title.strip():
        raise ValueError("title must not be empty")

    if not description or not description.strip():
        raise ValueError("description must not be empty")

    masked_title = pii.mask_pii(title.strip())
    masked_description = pii.mask_pii(description.strip())
    return f"{masked_title}\n\n{masked_description}"


def content_hash(text: str) -> str:
    """Return the SHA-256 hex digest of the embedding source text."""
    if not isinstance(text, str):
        raise ValueError("text must be a string")

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _validate_vector(
    values: Iterable[float],
    *,
    expected_dimensions: int | None = None,
) -> tuple[float, ...]:
    """Validate a numeric vector and optionally enforce its length."""
    try:
        items = list(values)
    except TypeError as exc:
        raise ValueError("embedding must be an iterable of numbers") from exc

    if not items:
        raise ValueError("embedding must not be empty")

    normalized: list[float] = []

    for value in items:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("embedding values must be numbers")

        number = float(value)

        if not math.isfinite(number):
            raise ValueError("embedding values must be finite")

        normalized.append(number)

    if (
        expected_dimensions is not None
        and len(normalized) != expected_dimensions
    ):
        raise ValueError(
            "embedding must contain "
            f"{expected_dimensions} dimensions, got {len(normalized)}"
        )

    return tuple(normalized)


def serialize_embedding(values: Sequence[float]) -> str:
    """Serialize a vector as compact JSON with fixed precision."""
    vector = _validate_vector(values)
    rounded = [round(value, EMBEDDING_PRECISION) for value in vector]
    return json.dumps(rounded, separators=(",", ":"))


def parse_embedding(value: str) -> tuple[float, ...]:
    """Parse a JSON-encoded embedding and validate its contents."""
    if not isinstance(value, str):
        raise ValueError("stored embedding must be a string")

    try:
        decoded = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError("stored embedding is not valid JSON") from exc

    if not isinstance(decoded, list):
        raise ValueError("stored embedding must be a JSON array")

    return _validate_vector(decoded)


def cosine_similarity(
    left: Sequence[float],
    right: Sequence[float],
) -> float:
    """Return cosine similarity, or 0.0 when either vector is zero."""
    first = _validate_vector(left)
    second = _validate_vector(right)

    if len(first) != len(second):
        raise ValueError("vectors must have the same dimensions")

    dot_product = sum(a * b for a, b in zip(first, second, strict=True))
    first_norm = math.sqrt(sum(value * value for value in first))
    second_norm = math.sqrt(sum(value * value for value in second))

    if first_norm == 0.0 or second_norm == 0.0:
        return 0.0

    similarity = dot_product / (first_norm * second_norm)
    return max(-1.0, min(1.0, similarity))


def _raise_provider_error(exc: BaseException, timeout_ms: int) -> NoReturn:
    """Map a Gemini failure to the shared LLM error hierarchy."""
    if isinstance(exc, errors.APIError):
        if exc.code == 429:
            raise llm.LLMRateLimitError(
                "Gemini rate limit reached. Please wait and try again later."
            ) from exc

        detail = exc.message or "request failed"
        raise llm.LLMAPIError(
            f"Gemini API request failed ({exc.code}): {detail}"
        ) from exc

    if isinstance(exc, llm._TIMEOUT_EXCEPTIONS):
        raise llm.LLMTimeoutError(
            f"Gemini request timed out after {timeout_ms} ms."
        ) from exc

    if isinstance(exc, llm._HTTP_EXCEPTIONS):
        raise llm.LLMAPIError(
            "Could not reach the Gemini API. Check your network connection."
        ) from exc

    raise exc


def embed_texts(
    texts: Sequence[str],
    *,
    model: str | None = None,
    dimensions: int | None = None,
) -> list[list[float]]:
    """Embed texts with Gemini using the semantic-similarity task type.

    This call is synchronous because the google-genai SDK is synchronous.
    FastAPI request handlers must call :func:`embed_texts_async` instead.
    """
    source_texts = list(texts)

    if not source_texts:
        return []

    for text in source_texts:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("texts must contain non-empty strings")

    api_key = llm._require_api_key()
    embedding_model = (
        model if model is not None else embedding_model_name()
    )
    embedding_size = (
        dimensions if dimensions is not None else embedding_dimensions()
    )

    if embedding_size < 1:
        raise ValueError("dimensions must be a positive integer")

    timeout_ms = llm._timeout_ms()
    config = types.EmbedContentConfig(
        task_type=EMBEDDING_TASK_TYPE,
        output_dimensionality=embedding_size,
    )

    try:
        with llm._create_client(api_key, timeout_ms) as client:
            response = client.models.embed_content(
                model=embedding_model,
                contents=source_texts,
                config=config,
            )
    except errors.APIError as exc:
        _raise_provider_error(exc, timeout_ms)
    except llm._TIMEOUT_EXCEPTIONS as exc:
        _raise_provider_error(exc, timeout_ms)
    except llm._HTTP_EXCEPTIONS as exc:
        _raise_provider_error(exc, timeout_ms)

    embeddings = getattr(response, "embeddings", None)

    if not embeddings:
        raise llm.LLMAPIError("Gemini returned no embeddings.")

    if len(embeddings) != len(source_texts):
        raise llm.LLMAPIError(
            "Gemini returned a different number of embeddings than inputs."
        )

    vectors: list[list[float]] = []

    for item in embeddings:
        values = getattr(item, "values", None)

        try:
            vector = _validate_vector(
                values,
                expected_dimensions=embedding_size,
            )
        except ValueError as exc:
            raise llm.LLMAPIError(str(exc)) from exc

        vectors.append(list(vector))

    return vectors


async def embed_texts_async(
    texts: Sequence[str],
    *,
    model: str | None = None,
    dimensions: int | None = None,
) -> list[list[float]]:
    """Run the synchronous Gemini embedding call in a worker thread."""
    return await run_in_threadpool(
        embed_texts,
        texts,
        model=model,
        dimensions=dimensions,
    )


def embedding_is_current(
    row: TicketEmbedding | None,
    *,
    model: str,
    dimensions: int,
    digest: str,
) -> bool:
    """Return True when a cached row matches the current embedding config."""
    return (
        row is not None
        and row.model == model
        and row.dimensions == dimensions
        and row.content_hash == digest
    )


def cached_vector(
    row: TicketEmbedding | None,
    *,
    model: str,
    dimensions: int,
    digest: str,
) -> tuple[float, ...] | None:
    """Return a usable cached vector, or None when it must be regenerated."""
    if not embedding_is_current(
        row,
        model=model,
        dimensions=dimensions,
        digest=digest,
    ):
        return None

    if row is None:
        return None

    try:
        vector = parse_embedding(row.embedding)
    except ValueError:
        return None

    if len(vector) != dimensions:
        return None

    return vector


def get_embedding(session: Session, ticket_id: int) -> TicketEmbedding | None:
    """Return the cached embedding row for a ticket, if present."""
    return session.scalar(
        select(TicketEmbedding).where(
            TicketEmbedding.ticket_id == ticket_id
        )
    )


def store_embedding(
    session: Session,
    ticket: Ticket,
    values: Sequence[float],
    *,
    model: str,
    dimensions: int,
    digest: str,
) -> TicketEmbedding:
    """Insert or update the cached embedding for a ticket."""
    if ticket.id is None:
        raise ValueError("ticket must be persisted before storing an embedding")

    vector = _validate_vector(values, expected_dimensions=dimensions)
    row = get_embedding(session, ticket.id)
    now = to_naive_utc(utc_now())

    if row is None:
        row = TicketEmbedding(
            ticket_id=ticket.id,
            model=model,
            dimensions=dimensions,
            embedding=serialize_embedding(vector),
            content_hash=digest,
            created_at=now,
        )
        session.add(row)
    else:
        row.model = model
        row.dimensions = dimensions
        row.embedding = serialize_embedding(vector)
        row.content_hash = digest
        row.created_at = now

    session.flush()
    return row


def ensure_embedding(
    session: Session,
    ticket: Ticket,
    *,
    model: str | None = None,
    dimensions: int | None = None,
    force: bool = False,
) -> EmbeddingResult:
    """Return a current embedding, generating and caching it when needed."""
    embedding_model = (
        model if model is not None else embedding_model_name()
    )
    embedding_size = (
        dimensions if dimensions is not None else embedding_dimensions()
    )

    if embedding_size < 1:
        raise ValueError("dimensions must be a positive integer")

    if ticket.id is None:
        raise ValueError("ticket must be persisted before embedding")

    text = build_ticket_text(ticket.title, ticket.description)
    digest = content_hash(text)
    row = get_embedding(session, ticket.id)

    if not force:
        cached = cached_vector(
            row,
            model=embedding_model,
            dimensions=embedding_size,
            digest=digest,
        )

        if cached is not None:
            return EmbeddingResult(
                ticket_id=ticket.id,
                embedding=cached,
                model=embedding_model,
                dimensions=embedding_size,
                content_hash=digest,
                reused=True,
            )

    vectors = embed_texts(
        [text],
        model=embedding_model,
        dimensions=embedding_size,
    )
    vector = _validate_vector(
        vectors[0],
        expected_dimensions=embedding_size,
    )
    store_embedding(
        session,
        ticket,
        vector,
        model=embedding_model,
        dimensions=embedding_size,
        digest=digest,
    )

    return EmbeddingResult(
        ticket_id=ticket.id,
        embedding=vector,
        model=embedding_model,
        dimensions=embedding_size,
        content_hash=digest,
        reused=False,
    )


def _ticket_summary(ticket: Ticket) -> _TicketSummary:
    """Copy the ticket fields needed after the session commits."""
    if ticket.id is None:
        raise ValueError("ticket must be persisted before similarity search")

    return _TicketSummary(
        id=ticket.id,
        title=ticket.title,
        description=ticket.description,
        status=ticket.status,
        category=ticket.category,
        priority=ticket.priority,
    )


def _candidate_stmt(
    source: Ticket,
    current_user: User,
) -> Select[tuple[Ticket]]:
    """Build the SQL-level visible resolved-ticket candidate query."""
    stmt = select(Ticket).where(
        Ticket.status == TicketStatus.RESOLVED.value,
        Ticket.id != source.id,
    )

    if current_user.role == "employee":
        stmt = stmt.where(Ticket.user_id == current_user.id)

    return stmt.order_by(Ticket.id)


async def _load_embedding_rows(
    db: AsyncSession,
    ticket_ids: Sequence[int],
) -> dict[int, TicketEmbedding]:
    """Load cached embedding rows for the given ticket ids."""
    if not ticket_ids:
        return {}

    rows = await db.scalars(
        select(TicketEmbedding).where(
            TicketEmbedding.ticket_id.in_(ticket_ids)
        )
    )
    return {row.ticket_id: row for row in rows.all()}


async def _store_embedding_async(
    db: AsyncSession,
    ticket_id: int,
    values: Sequence[float],
    *,
    model: str,
    dimensions: int,
    digest: str,
) -> None:
    """Insert or update one cached embedding atomically."""
    vector = _validate_vector(values, expected_dimensions=dimensions)
    stmt = sqlite_insert(TicketEmbedding).values(
        ticket_id=ticket_id,
        model=model,
        dimensions=dimensions,
        embedding=serialize_embedding(vector),
        content_hash=digest,
        created_at=to_naive_utc(utc_now()),
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["ticket_id"],
        set_={
            "model": stmt.excluded.model,
            "dimensions": stmt.excluded.dimensions,
            "embedding": stmt.excluded.embedding,
            "content_hash": stmt.excluded.content_hash,
            "created_at": stmt.excluded.created_at,
        },
    )
    await db.execute(stmt)


async def similar_resolved_tickets(
    db: AsyncSession,
    source: Ticket,
    current_user: User,
    limit: int,
) -> SimilarTicketsResult:
    """Rank visible resolved tickets against the source ticket.

    Candidate visibility is enforced in SQL. The source and candidates use
    cached embeddings when they match the configured model, dimensions, and
    text hash; otherwise the missing vectors are generated in one or more
    off-event-loop Gemini calls and cached.
    """
    if limit < 1 or limit > 10:
        raise ValueError("limit must be between 1 and 10")

    source_summary = _ticket_summary(source)
    model = embedding_model_name()
    dimensions = embedding_dimensions()

    candidates = list(
        (await db.scalars(_candidate_stmt(source, current_user))).all()
    )

    if not candidates:
        return SimilarTicketsResult(
            ticket_id=source_summary.id,
            model=model,
            dimensions=dimensions,
            limit=limit,
            items=(),
        )

    summaries = [
        source_summary,
        *(_ticket_summary(candidate) for candidate in candidates),
    ]
    rows = await _load_embedding_rows(
        db,
        [summary.id for summary in summaries],
    )

    texts: dict[int, str] = {}
    digests: dict[int, str] = {}
    vectors: dict[int, tuple[float, ...]] = {}
    missing: list[int] = []

    for summary in summaries:
        text = build_ticket_text(summary.title, summary.description)
        digest = content_hash(text)
        texts[summary.id] = text
        digests[summary.id] = digest
        cached = cached_vector(
            rows.get(summary.id),
            model=model,
            dimensions=dimensions,
            digest=digest,
        )

        if cached is None:
            missing.append(summary.id)
        else:
            vectors[summary.id] = cached

    for start in range(0, len(missing), MAX_EMBED_BATCH):
        batch_ids = missing[start : start + MAX_EMBED_BATCH]
        batch_vectors = await embed_texts_async(
            [texts[ticket_id] for ticket_id in batch_ids],
            model=model,
            dimensions=dimensions,
        )

        if len(batch_vectors) != len(batch_ids):
            raise llm.LLMAPIError(
                "Gemini returned a different number of embeddings than inputs."
            )

        for ticket_id, values in zip(batch_ids, batch_vectors, strict=True):
            try:
                vector = _validate_vector(
                    values,
                    expected_dimensions=dimensions,
                )
            except ValueError as exc:
                raise llm.LLMAPIError(str(exc)) from exc

            vectors[ticket_id] = vector
            await _store_embedding_async(
                db,
                ticket_id,
                vector,
                model=model,
                dimensions=dimensions,
                digest=digests[ticket_id],
            )

        await db.commit()

    source_vector = vectors[source_summary.id]
    scored = [
        (summary, cosine_similarity(source_vector, vectors[summary.id]))
        for summary in summaries[1:]
    ]
    scored.sort(key=lambda item: (-item[1], -item[0].id))

    items = tuple(
        SimilarTicket(
            id=summary.id,
            title=summary.title,
            description=summary.description,
            status=summary.status,
            category=summary.category,
            priority=summary.priority,
            similarity=round(similarity, 4),
        )
        for summary, similarity in scored[:limit]
    )

    return SimilarTicketsResult(
        ticket_id=source_summary.id,
        model=model,
        dimensions=dimensions,
        limit=limit,
        items=items,
    )
