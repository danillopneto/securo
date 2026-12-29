"""Payouts read from the bank's credits, until a statement brings them (ADR F0052).

A credit whose description names what paid ("RENDIMENTO ABCD11") becomes a
payout with source "bank". The statement stays the record: once it has the same
money, the bank's row goes. One the statement seems to contradict waits for the
person and counts nowhere until then.
"""

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.payout import BANK, CONFIRMED, PENDING, Payout
from app.models.transaction import Transaction
from app.services.payout_service import _SAME_PAYOUT_DAYS, _asset_codes, _text
from app.services.payout_statements import B3

_TICKER = re.compile(r"\b[A-Z]{4}\d{1,2}\b")
# In this order: "JUROS S/ CAPITAL" is not plain interest. An amortization gives
# back what was invested, so it is not here.
_KINDS = (
    (re.compile(r"\b(JCP|JSCP)\b|\bJUROS S(/|OBRE) ?(O )?CAP"), "interest_on_equity"),
    (re.compile(r"\bDIVIDENDOS?\b"), "dividend"),
    (re.compile(r"\bRENDIMENTOS?\b"), "yield"),
)
# Narrows the query; `_KINDS` decides.
_WORDS = ("jcp", "jscp", "juros s", "dividendo", "rendimento")


@dataclass(frozen=True)
class _Credit:
    transaction_id: uuid.UUID
    user_id: uuid.UUID
    code: str
    kind: str
    date: date
    amount: Decimal
    currency: str
    institution: str


def read_description(description: str, codes: set[str]) -> Optional[tuple[str, str]]:
    """The code, one of `codes`, and the kind of payout a credit's description
    says it is. Nothing when it names no known asset, or more than one."""
    text = _text(description)
    kind = next((kind for pattern, kind in _KINDS if pattern.search(text)), None)
    named = set(_TICKER.findall(text)) & codes
    if kind is None or len(named) != 1:
        return None
    return named.pop(), kind


async def _credits(
    session: AsyncSession, workspace_id: uuid.UUID, codes: dict[uuid.UUID, set[str]]
) -> list[_Credit]:
    """The credits that say they are a payout, oldest first."""
    # A rule may have renamed it: what the bank wrote is what counts.
    written = func.coalesce(Transaction.original_description, Transaction.description)
    rows = await session.execute(
        select(Transaction, Account)
        .join(Account, Account.id == Transaction.account_id)
        .where(
            Transaction.workspace_id == workspace_id,
            Transaction.type == "credit",
            Transaction.status == "posted",
            # A forecast repeats an old credit's words and never came from the bank.
            Transaction.source != "recurring",
            Transaction.is_ignored.is_(False),
            Transaction.amount > 0,
            Transaction.date <= app_today(),
            Account.type != "credit_card",
            or_(*(written.ilike(f"%{word}%") for word in _WORDS)),
        )
        .order_by(Transaction.date, Transaction.id)
    )
    found = []
    for transaction, account in rows:
        read = read_description(
            transaction.original_description or transaction.description,
            codes.get(account.user_id, set()),
        )
        if read is not None:
            found.append(_Credit(
                transaction.id, account.user_id, read[0], read[1], transaction.date,
                transaction.amount, transaction.currency, account.shown_name[:255],
            ))
    return found


def _on_record(credits: list[_Credit], recorded: list[Payout]) -> set[uuid.UUID]:
    """The credits a statement or the person already has, one for one: the same
    money of the same asset within a few days, the closest days first."""
    by_asset: dict[tuple, list[Payout]] = defaultdict(list)
    for payout in recorded:
        by_asset[(payout.user_id, payout.code.upper(), payout.currency, payout.amount)].append(payout)
    pairs = [
        (abs(credit.date - payout.date), credit.transaction_id, payout.id)
        for credit in credits
        for payout in by_asset.get((credit.user_id, credit.code, credit.currency, credit.amount), [])
        if abs(credit.date - payout.date) <= _SAME_PAYOUT_DAYS
    ]
    taken: set[uuid.UUID] = set()
    used: set[uuid.UUID] = set()
    for _, transaction_id, payout_id in sorted(pairs):
        if transaction_id not in taken and payout_id not in used:
            taken.add(transaction_id)
            used.add(payout_id)
    return taken


class _Doubts:
    """What makes a credit no statement has look like something else."""

    def __init__(self, recorded: list[Payout]):
        # The days each imported statement of a person covers. Only its rows are
        # stored, so it is taken to end on its last payout.
        self._covered: dict[tuple[uuid.UUID, Optional[uuid.UUID]], tuple[date, date]] = {}
        self._paid: dict[tuple[uuid.UUID, str, str], list[date]] = defaultdict(list)
        self._credited: dict[tuple[uuid.UUID, str, str, Decimal], list[date]] = defaultdict(list)
        for payout in recorded:
            if payout.source == B3:
                key = (payout.user_id, payout.import_id)
                first, last = self._covered.get(key, (payout.date, payout.date))
                self._covered[key] = (min(first, payout.date), max(last, payout.date))
            if not payout.is_dismissed:
                self._paid[(payout.user_id, payout.code.upper(), payout.kind)].append(payout.date)

    def about(self, credit: _Credit) -> bool:
        """Whether a statement covers the day without it, or has the same kind
        for the asset days away. Two credits are both real money unless they
        are of one amount, as from a bank connected twice."""
        asset = (credit.user_id, credit.code, credit.kind)
        credited = self._credited[(*asset, credit.amount)]
        near = any(
            abs(day - credit.date) <= _SAME_PAYOUT_DAYS for day in [*self._paid[asset], *credited]
        )
        credited.append(credit.date)
        return near or any(
            user_id == credit.user_id and first <= credit.date <= last
            for (user_id, _), (first, last) in self._covered.items()
        )


async def _names(
    session: AsyncSession, workspace_id: uuid.UUID, recorded: list[Payout]
) -> dict[uuid.UUID, dict[str, str]]:
    """What each person's assets are called, by code, sold ones included; the
    statement's name last, as it is the one the page shows."""
    names: dict[uuid.UUID, dict[str, str]] = defaultdict(dict)
    for asset in await session.scalars(
        select(Asset).where(Asset.workspace_id == workspace_id).order_by(Asset.id)
    ):
        names[asset.user_id].update(dict.fromkeys(_asset_codes(asset), asset.name[:255]))
    for payout in recorded:
        names[payout.user_id][payout.code.upper()] = payout.name
    return names


async def credit_ids(session: AsyncSession, workspace_id: uuid.UUID) -> set[uuid.UUID]:
    """The transactions that say they are a payout, on record or not."""
    recorded = await session.scalars(
        select(Payout).where(Payout.workspace_id == workspace_id, Payout.source != BANK)
    )
    names = await _names(session, workspace_id, list(recorded))
    found = await _credits(session, workspace_id, {user: set(of) for user, of in names.items()})
    return {credit.transaction_id for credit in found}


async def refresh(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    """Make the bank's payouts what its credits and the statements say now, and
    return how many changed. The caller holds the workspace's lock and commits."""
    payouts = list(
        await session.scalars(
            select(Payout).where(Payout.workspace_id == workspace_id).order_by(Payout.date, Payout.id)
        )
    )
    recorded = [payout for payout in payouts if payout.source != BANK]
    stored = {payout.transaction_id: payout for payout in payouts if payout.source == BANK}

    names = await _names(session, workspace_id, recorded)
    credits = await _credits(session, workspace_id, {user: set(of) for user, of in names.items()})
    on_record = _on_record(credits, recorded)
    doubts = _Doubts(recorded)
    changed = 0
    kept = set()
    for credit in credits:
        row = stored.get(credit.transaction_id)
        if credit.transaction_id in on_record or (row is not None and row.is_dismissed):
            continue
        kept.add(credit.transaction_id)
        review = PENDING if doubts.about(credit) else None
        values = {
            "user_id": credit.user_id, "code": credit.code, "kind": credit.kind,
            "name": names[credit.user_id][credit.code], "date": credit.date,
            "amount": credit.amount, "currency": credit.currency, "institution": credit.institution,
            # The person's answer stands.
            "review": CONFIRMED if row is not None and row.review == CONFIRMED else review,
        }
        if row is None:
            session.add(Payout(
                id=uuid.uuid4(), workspace_id=workspace_id, source=BANK, is_dismissed=False,
                transaction_id=credit.transaction_id, tax=Decimal("0"), **values,
            ))
            changed += 1
        elif any(getattr(row, field) != value for field, value in values.items()):
            for field, value in values.items():
                setattr(row, field, value)
            changed += 1
    for transaction_id, row in stored.items():
        # A deleted one is kept, so that its credit does not bring it back.
        if transaction_id not in kept and not row.is_dismissed:
            await session.delete(row)
            changed += 1
    await session.flush()
    return changed
