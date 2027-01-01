"""The note a read receipt leaves on its transaction (ADR F0070).

The model that reads the photos also says, in a few words, what was bought. It
is kept as the transaction's own note, marked as written by AI, and only where
the person has none.
"""
from __future__ import annotations

import re
import uuid
from typing import Any, Optional

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.models.user import User
from app.services.push_text import language

MAX_SUMMARY = 120
_MARK = {"en": "(written by AI)", "pt-BR": "(gerado por IA)"}

_FIELD = """  "summary": string or null,    // what was bought, in a few words; see the last rule"""
_RULE = """- "summary" is written in the language "{language}", in at most 80 characters, for someone who sees only the shop's name: the kind of products and the main ones, by their everyday names instead of the abbreviations printed, such as "Hygiene products: shampoo and soap". For one or two products, just name them. Leave out the shop, the date, prices and personal data. When the paper does not say what was paid for, as on a card slip or a transfer, use null: never guess from the shop's name."""


def asking_summary(prompt: str, locale: str) -> str:
    """A receipt's transcription prompt, asking also for what was bought."""
    start, rest = prompt.split('  "currency":', 1)
    return f'{start}{_FIELD}\n  "currency":{rest}\n{_RULE.format(language=locale)}'


def clean_summary(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    # No "#": in a note it starts a tag.
    text = " ".join(value.replace("#", " ").split()).rstrip(".")
    if not any(char.isalnum() for char in text) or text.lower() in ("null", "none", "n/a"):
        return None
    return text if len(text) <= MAX_SUMMARY else text[: MAX_SUMMARY - 1].rstrip() + "…"


async def person_locale(session: AsyncSession, user_id: Optional[uuid.UUID]) -> str:
    """The language a person reads the app in."""
    preferences = await session.scalar(select(User.preferences).where(User.id == user_id))
    locale = (preferences or {}).get("language")
    # It goes into a prompt: nothing but a language code.
    return locale if isinstance(locale, str) and re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z]{2,4})?", locale) else "en"


async def write_note(
    session: AsyncSession, transaction: Transaction, summary: Optional[str], locale: str
) -> Optional[str]:
    """Leave the summary as the transaction's note, unless it has one. Does not commit."""
    if not summary:
        return None
    note = f"{summary} {_MARK[language(locale)]}"
    # Decided by the database: a note typed meanwhile wins.
    written = await session.execute(
        update(Transaction)
        .where(
            Transaction.id == transaction.id,
            Transaction.workspace_id == transaction.workspace_id,
            func.trim(func.coalesce(Transaction.notes, "")) == "",
        )
        .values(notes=note)
        .execution_options(synchronize_session=False)
    )
    if getattr(written, "rowcount", 0) != 1:
        return None
    await session.refresh(transaction, ["notes"])
    return note


async def take_note_back(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID, note: Optional[str]
) -> None:
    """Remove a note `write_note` left, if nobody changed it since. Does not commit."""
    if note:
        await session.execute(
            update(Transaction)
            .where(
                Transaction.id == transaction_id, Transaction.workspace_id == workspace_id, Transaction.notes == note
            )
            .values(notes=None)
        )
