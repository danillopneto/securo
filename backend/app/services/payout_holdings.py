"""Which holding a payout belongs to (ADR F0061). It only reads.

One rule for every screen that adds up what a holding paid: the returns, the
payouts page's By asset tab, the stock market page and the investments report.
The payouts' history does not use it: it has every payout there is.

A statement says for how many units a broker paid. That, against the units the
ledger had, tells a holding moved to another broker (the same units, paid by a
new name) from a position of its own kept elsewhere.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.asset_transaction import AssetTransaction
from app.models.payout import IN_HOLDING, NOT_IN_HOLDING, Payout, counted
from app.services.asset_transaction_service import _replay_order, _units_after_split
from app.services.payout_service import _asset_codes, _is_held, class_of

# What trades in units a statement can be checked against.
LISTED = ("stock", "reit", "etf")

_ZERO = Decimal("0")
_ONE = Decimal("1")
# A payment is for the units of the ex-date, which no statement has. A real
# estate fund pays within weeks of it.
_SINCE_EX_DATE = timedelta(days=60)
# Past this many brokers in one payment, only all of them together are tried.
_MAX_BROKERS = 8

_Share = tuple[Asset, Decimal]


@dataclass
class Placement:
    # Payout -> the holdings it belongs to and the part of each. Empty: none.
    payers: dict[uuid.UUID, list[_Share]] = field(default_factory=dict)
    # The ones the ledger neither confirms nor rules out. In no holding until
    # the person answers.
    unsure: set[uuid.UUID] = field(default_factory=set)


class _Holding:
    """An asset with the units it had on any day."""

    def __init__(self, asset: Asset, trades: list[AssetTransaction]):
        self.asset = asset
        self.trades = sorted(trades, key=_replay_order)
        # None: nothing says it was bought after some payout.
        self.since: Optional[date] = self.trades[0].date if self.trades else asset.purchase_date

    def units_on(self, day: date) -> Decimal:
        if not self.trades:
            sold = self.asset.sell_date is not None and self.asset.sell_date <= day
            return _ZERO if sold else Decimal(self.asset.units or 0)
        units = _ZERO
        for trade in self.trades:
            if trade.date > day:
                break
            if trade.kind == "split":
                units = _units_after_split(units, trade)
            else:
                units += trade.quantity if trade.kind == "buy" else -trade.quantity
        return units

    def left_by(self, day: date) -> date:
        """The last day up to `day` that it was sold on."""
        if not self.trades:
            return self.asset.sell_date or date.min
        return max((t.date for t in self.trades if t.kind == "sell" and t.date <= day), default=date.min)


def _payers(holdings: list[_Holding], day: date) -> list[_Share]:
    """Who gets which part of a payout of `day`: by the units each held then.

    A payout can arrive after everything was sold; it is of the one sold last."""
    known = [h for h in holdings if h.since is None or h.since <= day]
    if len(known) < 2:
        return [(h.asset, _ONE) for h in known]
    units = [(h, h.units_on(day)) for h in known]
    held = [(h, count) for h, count in units if count > 0]
    if not held:
        return [(max(known, key=lambda h: h.left_by(day)).asset, _ONE)]
    total = sum((count for _, count in held), _ZERO)
    return [(h.asset, count / total) for h, count in held]


def _shares(assets: list[Asset]) -> list[_Share]:
    """Titles have no ledger to go by: each gets its part by today's units, or
    the same part when those are not all known."""
    units = [Decimal(asset.units or 0) for asset in assets]
    total = sum(units)
    if any(count <= 0 for count in units):
        return [(asset, _ONE / len(assets)) for asset in assets]
    return [(asset, count / total) for asset, count in zip(assets, units, strict=True)]


def _counts(holdings: list[_Holding], day: date) -> tuple[set[Decimal], set[Decimal]]:
    """How many units there were, all holdings together: on any day the payment
    can be for, and on any day before it."""
    start = day - _SINCE_EX_DATE
    traded = {t.date for h in holdings for t in h.trades if t.date <= day}

    def units(days: Iterable[date]) -> set[Decimal]:
        return {sum((h.units_on(d) for h in holdings), _ZERO) for d in days} - {_ZERO}

    return units({start} | {d for d in traded if d > start}), units(traded)


def _told_apart(
    paid: dict[str, Decimal], recent: set[Decimal], ever: set[Decimal]
) -> tuple[set[str], set[str]]:
    """The brokers of one payment that paid for these units, and the ones it
    can't be said of. The rest paid for units kept apart."""
    names = sorted(paid)
    sizes = range(1, len(names) + 1) if len(names) <= _MAX_BROKERS else [len(names)]
    groups = [set(group) for size in sizes for group in combinations(names, size)]
    for counts in (recent, ever):
        fits = [group for group in groups if sum((paid[n] for n in group), _ZERO) in counts]
        if fits:
            sure = set.intersection(*fits)
            return sure, set.union(*fits) - sure
    # More units than the ledger ever had: it misses a purchase, as when a bank
    # reports the units before the trade is entered.
    most = max(ever, default=_ZERO)
    sure = {name for name in names if paid[name] > most}
    return sure, set(names) - sure


def place(
    payouts: list[Payout], assets: list[Asset], trades: Iterable[AssetTransaction]
) -> Placement:
    """Where each payout belongs. `payouts` are the ones that count."""
    ledgers: dict[uuid.UUID, list[AssetTransaction]] = defaultdict(list)
    for trade in trades:
        ledgers[trade.asset_id].append(trade)
    by_id = {asset.id: asset for asset in assets}
    by_code: dict[tuple[uuid.UUID, str], list[_Holding]] = defaultdict(list)
    for asset in assets:
        # Archived without a sale is hidden everywhere: it would take a part away.
        if not asset.is_archived or asset.sell_date is not None:
            holding = _Holding(asset, ledgers[asset.id])
            for code in _asset_codes(asset):
                by_code[(asset.user_id, code)].append(holding)

    placed = Placement()
    # One payment of one asset, which each broker reports for its own units.
    # Not by kind: units lent out are paid as a reimbursement.
    payments: dict[tuple, list[Payout]] = defaultdict(list)
    ledger_of: dict[tuple[uuid.UUID, str], list[_Holding]] = {}
    for payout in payouts:
        chosen = by_id.get(payout.asset_id) if payout.asset_id is not None else None
        if chosen is not None:
            placed.payers[payout.id] = [(chosen, _ONE)]
            continue
        key = (payout.user_id, payout.code.upper())
        holdings = by_code.get(key, [])
        listed = [h for h in holdings if class_of(h.asset, payout.code, payout.name) in LISTED]
        if not listed:
            held = [h.asset for h in holdings if _is_held(h.asset)]
            placed.payers[payout.id] = _shares(held) if held else []
            continue
        payers = _payers(listed, payout.date)
        placed.payers[payout.id] = [] if payout.review == NOT_IN_HOLDING else payers
        if (
            payers
            and payout.review not in (IN_HOLDING, NOT_IN_HOLDING)
            and payout.amount > 0
            and payout.quantity is not None
            and payout.quantity > 0
            and all(h.trades for h in listed)
        ):
            ledger_of[key] = listed
            payments[(*key, payout.date, payout.unit_amount)].append(payout)

    for (user_id, code, day, _), rows in payments.items():
        paid: dict[str, Decimal] = defaultdict(Decimal)
        for row in rows:
            assert row.quantity is not None
            paid[row.institution or ""] += row.quantity
        sure, unsure = _told_apart(paid, *_counts(ledger_of[(user_id, code)], day))
        for row in rows:
            if (row.institution or "") in sure:
                continue
            placed.payers[row.id] = []
            if (row.institution or "") in unsure:
                placed.unsure.add(row.id)

    _follow_reversed(payouts, placed)
    return placed


def _follow_reversed(payouts: list[Payout], placed: Placement) -> None:
    """Money taken back goes where the payout it undoes went."""
    for back in payouts:
        if back.amount >= 0 or back.asset_id is not None:
            continue
        undone = max(
            (
                p for p in payouts
                if p.amount == -back.amount and p.date <= back.date and p.kind == back.kind
                and (p.user_id, p.code.upper(), p.currency)
                == (back.user_id, back.code.upper(), back.currency)
            ),
            key=lambda p: p.date, default=None,
        )
        if undone is not None and not placed.payers.get(undone.id):
            placed.payers[back.id] = []


async def load_placement(session: AsyncSession, workspace_id: uuid.UUID) -> Placement:
    payouts = await session.scalars(
        select(Payout)
        .where(Payout.workspace_id == workspace_id, counted())
        .order_by(Payout.date, Payout.id)
    )
    rows = list(payouts)
    if not rows:
        return Placement()
    assets = await session.scalars(
        select(Asset).where(Asset.workspace_id == workspace_id).order_by(Asset.id)
    )
    trades = await session.scalars(
        select(AssetTransaction).where(AssetTransaction.workspace_id == workspace_id)
    )
    return place(rows, list(assets), trades)
