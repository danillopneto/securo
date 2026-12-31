"""The payouts page's records, counted in the holdings' returns (ADR F0051).

Upstream's performance, yield and Income tab read `asset_incomes`. This writes
there one row per payout and holding, marked with `payout_id`, and keeps them
as the payouts say. The payout stays the record: these rows are only ever
written here, and all of them can be deleted and written again.
"""

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.asset_income import AssetIncome
from app.models.asset_transaction import AssetTransaction
from app.models.payout import BANK, Payout, counted
from app.models.workspace import Workspace
from app.services import payout_bank_service
from app.services.asset_income_service import CREDIT, paid_on, with_credit
from app.services.payout_holdings import LISTED, place
from app.services.payout_service import _SAME_PAYOUT_DAYS, _asset_codes, class_of

logger = logging.getLogger(__name__)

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


@dataclass
class _LinkedCredit:
    """A bank credit the person linked to one or more holdings."""

    amount: Decimal
    currency: str
    date: date
    incomes: list[tuple[uuid.UUID, uuid.UUID]]  # holding, income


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
    trades = await session.scalars(
        select(AssetTransaction).where(AssetTransaction.workspace_id == workspace_id)
    )
    placed = place(payouts, assets, trades)

    own = await _entered_by_hand(session, workspace_id)
    linked = await _linked_credits(session, workspace_id)
    codes = {asset.id: _asset_codes(asset) for asset in assets}
    for payout in payouts:  # Its own credit first: it can be no other payout's.
        if payout.source == BANK and payout.transaction_id is not None and payout.transaction_id in linked:
            _forget(own, linked[payout.transaction_id])
    own_credits = {p.transaction_id for p in payouts if p.source == BANK}
    others = {key: credit for key, credit in linked.items() if key not in own_credits}
    amounts = _after_reversals(payouts)
    wanted: dict[_Key, _Income] = {}
    for payout in payouts:
        income_type = _INCOME_TYPES.get(payout.kind)
        amount, tax = amounts.get(payout.id, (_ZERO, _ZERO))
        if income_type is None or amount <= 0:
            continue
        payers = [
            (asset, share)
            for asset, share in placed.payers[payout.id]
            # Fixed income stays out: what a title pays can already be in its redemption.
            if class_of(asset, payout.code, payout.name) in LISTED
        ]
        if not payers:
            continue
        if payout.source == BANK and payout.transaction_id in linked:
            continue  # The person's link says where this money belongs.
        if _take_linked(others, own, payout, amount, codes):
            continue
        shares = [share for _, share in payers]
        nets, taxes = _split(amount, shares), _split(tax, shares)
        for (asset, _), net, withheld in zip(payers, nets, taxes, strict=True):
            if net <= 0 or _take_same(own[asset.id], payout, net, withheld):
                continue
            wanted[(payout.id, asset.id)] = _Income(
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


async def _linked_credits(
    session: AsyncSession, workspace_id: uuid.UUID
) -> dict[uuid.UUID, _LinkedCredit]:
    """The credits linked to holdings, by transaction."""
    rows = await session.execute(
        with_credit(
            select(
                AssetIncome.id, AssetIncome.asset_id, CREDIT.id, CREDIT.amount, CREDIT.currency, CREDIT.date
            )
        ).where(
            AssetIncome.workspace_id == workspace_id,
            AssetIncome.payout_id.is_(None),
            CREDIT.id.is_not(None),
        )
    )
    linked: dict[uuid.UUID, _LinkedCredit] = {}
    for income_id, asset_id, credit_id, amount, currency, day in rows.all():
        credit = linked.setdefault(credit_id, _LinkedCredit(Decimal(amount), currency, day, []))
        credit.incomes.append((asset_id, income_id))
    return linked


def _forget(own: dict[uuid.UUID, list[tuple[AssetIncome, date]]], credit: _LinkedCredit) -> None:
    """Its rows stand for a payout already, so they stand for no other."""
    for asset_id, income_id in credit.incomes:
        own[asset_id] = [entry for entry in own[asset_id] if entry[0].id != income_id]


def _take_linked(
    credits: dict[uuid.UUID, _LinkedCredit],
    own: dict[uuid.UUID, list[tuple[AssetIncome, date]]],
    payout: Payout,
    amount: Decimal,
    codes: dict[uuid.UUID, set[str]],
) -> bool:
    """Whether the person linked this payout's credit to its asset. The whole
    credit is compared, since here a payout can be shared between two brokers'
    holdings while the link names one."""
    same = [
        (abs(credit.date - payout.date), str(key), key)
        for key, credit in credits.items()
        if credit.amount == amount
        and credit.currency == payout.currency
        and abs(credit.date - payout.date) <= _SAME_PAYOUT_DAYS
        and any(
            asset_id == payout.asset_id or payout.code.upper() in codes.get(asset_id, set())
            for asset_id, _ in credit.incomes
        )
    ]
    if not same:
        return False
    _forget(own, credits.pop(min(same)[2]))
    return True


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


async def follow_links(session: AsyncSession, workspace_id: uuid.UUID) -> None:
    """`refresh` right after the person linked, changed or removed a payout on
    a holding, so nothing shows twice until the hourly run. In a transaction of
    its own: what the person did is already saved, and stays if this fails."""
    try:
        if await refresh(session, workspace_id):
            await session.commit()
        else:
            await session.rollback()  # Nothing to write, only locks to let go.
    except Exception:
        await session.rollback()
        logger.exception("Could not refresh the payouts of workspace %s", workspace_id)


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
