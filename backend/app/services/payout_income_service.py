"""The payouts page's records, counted in the holdings' returns (ADR F0051).

Upstream's performance, yield and Income tab read `asset_incomes`. This writes
there one row per payout and holding, marked with `payout_id`, and keeps them
as the payouts say. The payout stays the record: these rows are only ever
written here, and all of them can be deleted and written again.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal
from typing import Optional

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.asset_income import AssetIncome
from app.models.asset_transaction import AssetTransaction
from app.models.payout import Payout, counted
from app.models.workspace import Workspace
from app.services import payout_bank_service
from app.services.asset_income_service import paid_on, with_credit
from app.services.asset_transaction_service import _replay_order, _units_after_split
from app.services.payout_service import _SAME_PAYOUT_DAYS, _asset_codes, class_of

# Fixed income stays out: what a title pays can already be in its redemption.
_CLASSES = ("stock", "reit", "etf")

# A fraction sold at auction is a sale, not income, so it has no type here.
_INCOME_TYPES = {
    "dividend": "dividend",
    "interest_on_equity": "interest_on_equity",
    "yield": "distribution",
    "interest": "interest",
    "reimbursement": "other",
    "other": "other",
}

_ZERO = Decimal("0")
_CENT = Decimal("0.01")

_Key = tuple[uuid.UUID, uuid.UUID]  # payout, asset


@dataclass(frozen=True)
class _Income:
    income_type: str
    currency: str
    amount: Decimal  # before tax
    tax_withheld: Decimal
    date: date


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


def _payers(holdings: list[_Holding], day: date) -> list[tuple[_Holding, Decimal]]:
    """Who gets which part of a payout of `day`: by the units each held then.

    A payout can arrive after everything was sold; it is of the one sold last."""
    known = [h for h in holdings if h.since is None or h.since <= day]
    if len(known) < 2:
        return [(h, Decimal(1)) for h in known]
    units = [(h, h.units_on(day)) for h in known]
    held = [(h, count) for h, count in units if count > 0]
    if not held:
        return [(max(known, key=lambda h: h.left_by(day)), Decimal(1))]
    total = sum((count for _, count in held), _ZERO)
    return [(h, count / total) for h, count in held]


def _split(amount: Decimal, shares: list[Decimal]) -> list[Decimal]:
    """`amount` in whole cents by `shares`; the largest takes what is left."""
    parts = [(amount * share).quantize(_CENT, rounding=ROUND_DOWN) for share in shares]
    parts[shares.index(max(shares))] += amount - sum(parts, _ZERO)
    return parts


def _after_reversals(payouts: list[Payout]) -> dict[uuid.UUID, tuple[Decimal, Decimal]]:
    """Each payout's amount and tax, less what its payer took back later.

    A negative payout undoes the one of the same amount, else the newest ones
    before it. `asset_incomes` holds no negative amount."""
    left = {p.id: (Decimal(p.amount), Decimal(p.tax)) for p in payouts if p.amount > 0}
    series: dict[tuple, list[Payout]] = defaultdict(list)
    for payout in sorted(payouts, key=lambda p: (p.date, str(p.id))):
        series[(payout.user_id, payout.code.upper(), payout.kind, payout.currency)].append(payout)
    for rows in series.values():
        for reversal in (p for p in rows if p.amount < 0):
            back = -Decimal(reversal.amount)
            before = [p for p in reversed(rows) if p.amount > 0 and p.date <= reversal.date]
            before.sort(key=lambda p: left[p.id][0] != back)
            for payout in before:
                amount, tax = left[payout.id]
                taken = min(amount, back)
                if taken > 0:
                    left[payout.id] = (
                        amount - taken,
                        (tax * (amount - taken) / amount).quantize(_CENT),
                    )
                    back -= taken
    return left


async def _wanted(session: AsyncSession, workspace_id: uuid.UUID) -> dict[_Key, _Income]:
    payouts = list(
        await session.scalars(
            select(Payout)
            .where(Payout.workspace_id == workspace_id, counted())
            .order_by(Payout.date, Payout.id)
        )
    )
    if not payouts:
        return {}
    assets = list(
        await session.scalars(
            select(Asset).where(Asset.workspace_id == workspace_id).order_by(Asset.id)
        )
    )
    trades: dict[uuid.UUID, list[AssetTransaction]] = defaultdict(list)
    for trade in await session.scalars(
        select(AssetTransaction).where(AssetTransaction.workspace_id == workspace_id)
    ):
        trades[trade.asset_id].append(trade)
    by_id = {asset.id: _Holding(asset, trades[asset.id]) for asset in assets}
    by_code: dict[tuple[uuid.UUID, str], list[_Holding]] = defaultdict(list)
    for asset in assets:
        # Archived without a sale is hidden everywhere: it would take a part away.
        if not asset.is_archived or asset.sell_date is not None:
            for code in _asset_codes(asset):
                by_code[(asset.user_id, code)].append(by_id[asset.id])

    own = await _entered_by_hand(session, workspace_id)
    amounts = _after_reversals(payouts)
    wanted: dict[_Key, _Income] = {}
    for payout in payouts:
        income_type = _INCOME_TYPES.get(payout.kind)
        amount, tax = amounts.get(payout.id, (_ZERO, _ZERO))
        if income_type is None or amount <= 0:
            continue
        chosen = by_id.get(payout.asset_id) if payout.asset_id is not None else None
        payers = (
            [(chosen, Decimal(1))]
            if chosen is not None
            else _payers(by_code.get((payout.user_id, payout.code.upper()), []), payout.date)
        )
        payers = [
            (holding, share)
            for holding, share in payers
            if class_of(holding.asset, payout.code, payout.name) in _CLASSES
        ]
        if not payers:
            continue
        shares = [share for _, share in payers]
        nets, taxes = _split(amount, shares), _split(tax, shares)
        for (holding, _), net, withheld in zip(payers, nets, taxes, strict=True):
            if net <= 0 or _take_same(own[holding.asset.id], payout, net, withheld):
                continue
            wanted[(payout.id, holding.asset.id)] = _Income(
                income_type, payout.currency, net + withheld, withheld, payout.date
            )
    return wanted


async def _entered_by_hand(
    session: AsyncSession, workspace_id: uuid.UUID
) -> dict[uuid.UUID, list[tuple[AssetIncome, date]]]:
    """Payouts recorded on the holding itself or linked to a credit."""
    rows = await session.execute(
        with_credit(select(AssetIncome, paid_on())).where(
            AssetIncome.workspace_id == workspace_id, AssetIncome.payout_id.is_(None)
        )
    )
    own: dict[uuid.UUID, list[tuple[AssetIncome, date]]] = defaultdict(list)
    for income, day in rows.all():
        own[income.asset_id].append((income, day))
    return own


def _take_same(
    own: list[tuple[AssetIncome, date]], payout: Payout, net: Decimal, tax: Decimal
) -> bool:
    """Whether the holding already has this payout: the same money within a few
    days. Each one there stands for a single payout."""
    for index, (income, day) in enumerate(own):
        if (
            income.currency == payout.currency
            and abs(day - payout.date) <= _SAME_PAYOUT_DAYS
            and (income.amount - income.tax_withheld == net or income.amount == net + tax)
        ):
            del own[index]
            return True
    return False


async def refresh(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    """Make the workspace's rows what its payouts and holdings say now, and
    return how many changed. The bank's credits come first (ADR F0052): they
    are payouts too. The caller commits."""
    await session.flush()
    # One at a time. Not a plain FOR UPDATE, which every insert that points at
    # the workspace would wait for.
    await session.execute(
        select(Workspace.id).where(Workspace.id == workspace_id).with_for_update(key_share=True)
    )
    changed = await payout_bank_service.refresh(session, workspace_id)
    wanted = await _wanted(session, workspace_id)
    stored: dict[_Key, tuple[uuid.UUID, _Income]] = {}
    for row in await session.execute(
        select(
            AssetIncome.id, AssetIncome.payout_id, AssetIncome.asset_id, AssetIncome.income_type,
            AssetIncome.currency, AssetIncome.amount, AssetIncome.tax_withheld, AssetIncome.date,
        ).where(AssetIncome.workspace_id == workspace_id, AssetIncome.payout_id.is_not(None))
    ):
        stored[(row.payout_id, row.asset_id)] = (
            row.id, _Income(row.income_type, row.currency, row.amount, row.tax_withheld, row.date)
        )

    gone = [income_id for key, (income_id, _) in stored.items() if key not in wanted]
    for start in range(0, len(gone), 500):
        await session.execute(delete(AssetIncome).where(AssetIncome.id.in_(gone[start : start + 500])))
    changed += len(gone)
    for key, income in wanted.items():
        values = {
            "income_type": income.income_type, "currency": income.currency,
            "amount": income.amount, "tax_withheld": income.tax_withheld, "date": income.date,
        }
        if key not in stored:
            session.add(AssetIncome(
                workspace_id=workspace_id, payout_id=key[0], asset_id=key[1], **values
            ))
        elif stored[key][1] != income:
            await session.execute(
                update(AssetIncome).where(AssetIncome.id == stored[key][0]).values(**values)
            )
        else:
            continue
        changed += 1
    await session.flush()
    return changed
