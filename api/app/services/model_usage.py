"""What each text-model call cost, estimated, and which account it was for.

Image calls were already logged per business (`image_usage`, services/image_usage.py).
Text calls (plans, posts, research, Design DNA, photo checks) were not, so the backoffice
could not say what an account costs. This is the minimal log: one `model_usage` row per
Gemini or GPT text call, with token counts and an estimate from list prices. Never the prompt,
the answer or the key.

Attribution. `gemini.generate_json` knows nothing about accounts, so the account is
carried in a context variable:

* a request: `RequestScopeMiddleware` (app/main.py) opens an empty scope for every
  request; `deps.get_current_user` notes the user and `deps.get_business` the business.
  The scope is one mutable dict, and FastAPI's worker threads run in a copy of the
  request's context, so a note made in a dependency is seen by the endpoint's model call.
  With only a user noted, the reservation belongs to the account without a workspace.
* a background job (the month build, source analysis, the weekly research, the Design
  DNA rebuilt after a scan): `attributed(business_id)` around the job.

A call outside any scope, or with no account behind it (the anonymous landing preview,
/start before signup), is not logged: it belongs to no account.

Metered calls reserve and settle synchronously. For legacy hook-only callers, rows go to a background thread,
which retries briefly if SQLite is busy and otherwise drops the row with a log line. The
cost is an estimate, like `image_usage.est_cost_usd`, not an invoice line.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Iterator

log = logging.getLogger(__name__)

# Assumed list prices per 1M tokens (paid tier; thinking is billed as output), the same
# figures api/scripts/dna_smoke.py uses for its spend estimate. Unknown models get the
# Flash price: an estimate errs high rather than reading as free.
PRICES_PER_M = {
    "gemini-3.5-flash-lite": {"in": 0.10, "out": 0.40},
    # Standard Responses pricing, checked 2026-10-11. Cache writes replace ordinary
    # input pricing; reasoning is already separated by openai_text.usage_numbers.
    "gpt-6.1-sol": {"in": 2.00, "cached": 0.10, "write": 2.50, "out": 10.00},
    "gpt-6-luna": {"in": 0.10, "cached": 0.01, "write": 0.125, "out": 0.50},
}
DEFAULT_PRICE = {"in": 0.50, "out": 3.00}

_scope: ContextVar[dict | None] = ContextVar("model_usage_scope", default=None)
_writer: ThreadPoolExecutor | None = None
_writer_lock = threading.Lock()


def estimate_cost(model: str, numbers: dict, *, rate=None) -> float:
    price = rate or current_rate((model or "").strip()) or DEFAULT_PRICE
    prompt = int(numbers.get("prompt_tokens") or 0)
    out = int(numbers.get("output_tokens") or 0) + int(numbers.get("thinking_tokens") or 0)
    cached = min(prompt, max(0, int(numbers.get("cached_input_tokens") or 0)))
    writes = min(prompt - cached, max(0, int(numbers.get("cache_write_tokens") or 0)))
    return round(((prompt - cached - writes) * price["in"]
                  + cached * price.get("cached", price["in"])
                  + writes * price.get("write", price["in"])
                  + out * price["out"]) / 1e6, 6)


# --- scope ------------------------------------------------------------------------------


def open_scope():
    """A fresh, empty scope for one request. Returns the reset token."""
    return _scope.set({})


def close_scope(token) -> None:
    _scope.reset(token)


def note_user(user_id: int, bind=None) -> None:
    holder = _scope.get()
    if holder is not None and user_id:
        holder["user_id"] = int(user_id)
        if bind is not None:
            holder.setdefault("bind", bind)


def note_business(business_id: int, bind=None) -> None:
    holder = _scope.get()
    if holder is not None and business_id:
        holder["business_id"] = int(business_id)
        if bind is not None:
            holder["bind"] = bind


@contextmanager
def scoped() -> Iterator[None]:
    """An empty scope for work that learns its business later (note_business)."""
    token = _scope.set({})
    try:
        yield
    finally:
        _scope.reset(token)


@contextmanager
def attributed(business_id: int, bind=None) -> Iterator[None]:
    """Model calls inside this block are counted for `business_id` (a background job)."""
    token = _scope.set({"business_id": int(business_id), **({"bind": bind} if bind is not None else {})})
    try:
        yield
    finally:
        _scope.reset(token)


# --- recording ------------------------------------------------------------------------


def _pool() -> ThreadPoolExecutor:
    global _writer
    with _writer_lock:
        if _writer is None:
            _writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="model-usage")
        return _writer


def record(model: str, numbers: dict) -> Future | None:
    """The gemini.USAGE_HOOKS hook: queue one row for the account in scope, if any."""
    holder = _scope.get()
    if not holder or not (holder.get("business_id") or holder.get("user_id")):
        return None
    row = {
        "business_id": holder.get("business_id"),
        "user_id": holder.get("user_id"),
        "model": (model or "")[:80],
        "prompt_tokens": int(numbers.get("prompt_tokens") or 0),
        "output_tokens": int(numbers.get("output_tokens") or 0),
        "thinking_tokens": int(numbers.get("thinking_tokens") or 0),
        "est_cost_usd": estimate_cost(model, numbers),
        "created_at": datetime.utcnow(),
    }
    try:
        return _pool().submit(_write, holder.get("bind"), row)
    except RuntimeError:  # pragma: no cover - interpreter shutting down
        return None


def _write(bind, row: dict) -> bool:
    from sqlalchemy.orm import Session

    from app.models import Business, ModelUsage

    if bind is None:
        from app.db import engine as bind
    for attempt in range(3):
        db = Session(bind=bind)
        try:
            business_id = row["business_id"]
            if not business_id and row["user_id"]:
                found = (
                    db.query(Business.id)
                    .filter(Business.user_id == row["user_id"])
                    .order_by(Business.id.desc())
                    .first()
                )
                business_id = found[0] if found else None
            if not business_id:
                return False
            db.add(
                ModelUsage(
                    business_id=business_id,
                    model=row["model"],
                    prompt_tokens=row["prompt_tokens"],
                    output_tokens=row["output_tokens"],
                    thinking_tokens=row["thinking_tokens"],
                    est_cost_usd=row["est_cost_usd"],
                    created_at=row["created_at"],
                )
            )
            db.commit()
            return True
        except Exception:
            db.rollback()
            if attempt == 2:
                log.warning("model usage: could not record a %s call", row["model"], exc_info=True)
                return False
            time.sleep(0.5 * (attempt + 1))
        finally:
            db.close()
    return False


def flush(timeout: float = 5.0) -> None:
    """Wait for queued rows (tests, and the end of a CLI job)."""
    if _writer is None:
        return
    _pool().submit(lambda: None).result(timeout=timeout)


def install() -> None:
    """Register the hook once (app/main.py and the CLI jobs)."""
    from app.services import gemini

    if record not in gemini.USAGE_HOOKS:
        gemini.USAGE_HOOKS.append(record)


def attribution() -> dict:
    return _scope.get() or {}


def tag(operation: str, strategy=None, post_uid: str = "") -> None:
    """Attach stable identifiers only. No business copy, filenames or prompts."""
    scope = _scope.get()
    if scope is not None:
        month = f"{strategy.year:04d}-{strategy.month:02d}" if strategy and strategy.year and strategy.month else ""
        scope.update(operation=operation[:32], campaign_month=month, post_uid=str(post_uid or "")[:80])


@contextmanager
def activity(operation: str, strategy=None, post_uid: str = ""):
    token = _scope.set(dict(attribution()))
    try:
        tag(operation, strategy, post_uid)
        yield
    finally:
        _scope.reset(token)


def scoped_account() -> bool:
    scope = attribution()
    return bool(scope.get("business_id") or scope.get("user_id"))


def current_rate(model: str, now=None) -> dict:
    if model == "gemini-3.8-flash":
        if (now or datetime.utcnow()) >= datetime(2027, 1, 1):
            return {"in": 1.5, "out": 7.5}
        return {"in": .75, "out": 3.75}
    return PRICES_PER_M.get(model) or {}


@contextmanager
def metered(model: str, *, text_bytes=0, images=0, output=0, audio_seconds=0):
    """One reservation per transport attempt, including retries and fallbacks.

    Missing provider usage or an ambiguous timeout keeps a hold. Parsing a
    completed response is downstream of settlement, even if its JSON is bad.
    """
    import math
    import uuid
    from sqlalchemy.orm import Session
    from app.db import engine
    from app.services import media_allowances as limits
    from app.errors import CodedError

    result = {}
    if not scoped_account():
        yield result
        return
    scope = attribution()
    if model == "whisper-1":
        ceiling = math.ceil(audio_seconds) * 100  # $0.006 per minute
    else:
        rate = current_rate(model)
        # Conservative framing, UTF-8 byte and image allowances. Bound the
        # supported request size below the large-context pricing threshold.
        inputs = text_bytes + 4096 + images * 16384
        if not rate or inputs > 270000 or not 0 < output <= 65536:
            raise CodedError(422, "unpriced_request", "לא ניתן לחשב את העלות לבקשה הזו. נסו לצמצם את החומרים.")
        ceiling = math.ceil(inputs * max(rate["in"], rate.get("write", 0)) + output * rate["out"])
    key = "assistant:" + uuid.uuid4().hex
    with Session(bind=scope.get("bind") or engine) as db:
        ticket = limits.reserve(db, scope.get("business_id") or 0, kind="assistant",
                                owner_id=scope.get("user_id"), key=key, model=model, ceiling=ceiling,
                                provider="openai" if model.startswith(("gpt-", "whisper")) else "gemini")
        try:
            yield result
        except Exception as exc:
            status = getattr(exc, "code", None) or getattr(getattr(exc, "response", None), "status_code", None)
            if isinstance(status, int) and status in {400, 401, 402, 403, 404, 413, 422, 429}:
                result["rejected"] = True
            raise
        finally:
            numbers = result.get("usage")
            if model != "whisper-1" and numbers and numbers.get("prompt_tokens", 0) > 0:
                cost = estimate_cost(model, numbers, rate=rate)
                limits.settle(db, ticket, state="succeeded", cost_usd=cost, expected_key=key,
                              numbers=numbers, basis="tokens")
            elif result.get("audio"):
                limits.settle(db, ticket, state="succeeded", cost_usd=ceiling/1e6, expected_key=key, basis="duration",
                              seconds=math.ceil(audio_seconds))
            elif result.get("rejected"):
                limits.settle(db, ticket, state="failed", cost_usd=0, expected_key=key, basis="rejected")
            else:
                limits.settle(db, ticket, state="unknown", expected_key=key)
