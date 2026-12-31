"""What investments paid (ADR F0012): the record, typing it in, importing it.

Payouts stand on their own: nothing here writes a transaction or an asset. Each
change is followed in the holdings' returns by `payout_income_service` (F0051).
"""

import asyncio
import re
import unicodedata
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal, Optional, cast

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.workspace_context import WorkspaceContext
from app.models.asset import Asset
from app.models.asset_group import AssetGroup
from app.models.collection import Collection
from app.models.payout import BANK, CONFIRMED, IN_HOLDING, NOT_IN_HOLDING, PENDING, Payout
from app.models.workspace import Workspace
from app.schemas.investments import AssetClass
from app.schemas.payouts import (
    CurrencyTotal,
    FileError,
    PayoutFileRead,
    PayoutImportRead,
    PayoutImportResult,
    PayoutKind,
    PayoutPerson,
    PayoutPreviewRead,
    PayoutRead,
    PayoutSource,
    PayoutsRead,
    PayoutWrite,
    PossibleDuplicate,
    UnreadKind,
    YearGap,
)
from app.services.fx_rate_service import convert_or_none
from app.services.investments_service import classify
from app.services.payout_statements import (
    B3,
    INTER_US,
    Statement,
    StatementError,
    StatementPayout,
    read_statement,
)
from app.services.workspace_service import list_members

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 24
MANUAL = "manual"
# How far apart a typed payout and the statement's can be and still look the same.
_SAME_PAYOUT_DAYS = timedelta(days=5)

DuplicateChoice = Literal["keep_manual", "replace_manual", "keep_both"]


# --- Which asset paid -------------------------------------------------------


def _asset_codes(asset: Asset) -> set[str]:
    """Every name a statement may know the asset by."""
    metadata = asset.external_metadata if isinstance(asset.external_metadata, dict) else {}
    ticker = (asset.ticker or "").upper().removesuffix(".SA")
    return {
        text.strip().upper()
        for text in (ticker, metadata.get("code"), asset.isin, asset.name)
        if isinstance(text, str) and text.strip()
    }


def _is_held(asset: Asset) -> bool:
    return (
        not asset.is_archived
        and (asset.sell_date is None or asset.sell_date > app_today())
        and asset.units != 0
    )


def asset_code(asset: Asset) -> str:
    """What to file a typed payout under, so it groups with imported ones."""
    metadata = asset.external_metadata if isinstance(asset.external_metadata, dict) else {}
    ticker = (asset.ticker or "").upper()
    if ticker and not ticker.startswith("TD:"):
        return ticker.removesuffix(".SA")
    code = metadata.get("code")
    # A treasury bond's code is its ISIN, while statements name the bond.
    if isinstance(code, str) and code.strip() and _text(metadata.get("subtype")) != "TREASURY":
        return code.strip().upper()[:255]
    return asset.name.strip()[:255]


class _Assets:
    """The workspace's assets, found by owner and code.

    The owner matters: two people can hold one ticker, and one's dividends are
    not the other's even after they sell."""

    def __init__(self, assets: list[Asset]):
        self._by_id = {asset.id: asset for asset in assets}
        self._by_code: dict[tuple[uuid.UUID, str], Asset] = {}
        self._wallets: dict[tuple[uuid.UUID, str], set[Optional[uuid.UUID]]] = defaultdict(set)
        # Held ones last, so they win over sold and archived ones.
        for asset in sorted(assets, key=_is_held):
            for code in _asset_codes(asset):
                self._by_code[(asset.user_id, code)] = asset
                self._wallets[(asset.user_id, code)].add(asset.group_id)

    def of(self, payout: Payout) -> Optional[Asset]:
        if payout.asset_id is not None and payout.asset_id in self._by_id:
            return self._by_id[payout.asset_id]
        return self._by_code.get((payout.user_id, payout.code.upper()))

    def wallets_of(self, payout: Payout) -> set[Optional[uuid.UUID]]:
        """Every wallet the payout's asset is in: one ticker can be held at two
        brokers, and statements don't say which wallet here is which. Empty when
        no asset is found."""
        if payout.asset_id is not None and payout.asset_id in self._by_id:
            return {self._by_id[payout.asset_id].group_id}
        return self._wallets.get((payout.user_id, payout.code.upper()), set())


async def _load_assets(session: AsyncSession, workspace_id: uuid.UUID) -> _Assets:
    rows = await session.scalars(
        select(Asset).where(Asset.workspace_id == workspace_id).order_by(Asset.id)
    )
    return _Assets(list(rows.all()))


# --- What kind of investment it was -----------------------------------------

_FIXED_INCOME = re.compile(
    r"^(CDB|RDB|LCI|LCA|LCD|LIG|LC|LF|CRI|CRA|DEB\w*|COE|TESOURO)\b"
)
_REAL_ESTATE = re.compile(r"\b(FII|FIAGRO|IMOB\w*)\b")
_INDEX_FUND = re.compile(r"\b(ETF|INDICE|INDEX)\b")
_FUND = re.compile(r"\b(FDO|FUNDO|FI|INFRA)\b")


# B3 reports these titles' interest before income tax, at rates that depend on
# each purchase, so what reached the account can't be worked out. LCI, LCA, CRI,
# CRA and infrastructure debentures pay no tax and come out the same.
_TAXED_TITLES = re.compile(r"^(CDB|RDB|LC|LF|COE|TESOURO)\b")


def _text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    plain = unicodedata.normalize("NFKD", value)
    return "".join(c for c in plain if not unicodedata.combining(c)).strip().upper()


def class_of(asset: Optional[Asset], code: str, name: str) -> AssetClass:
    """The asset's class when there is one, else what the statement's name says."""
    if asset is not None:
        known = classify(asset)[0]
        if known != "other":
            return known
    label = _text(name)
    if _FIXED_INCOME.match(label):
        return "fixed_income"
    # Shares end in 3 to 8, receipts of foreign ones in 31 to 39. Before the
    # names: a builder's share also says "imobiliário".
    if re.match(r"^[A-Z0-9]{4}([3-8]|3\d)$", code):
        return "stock"
    if _REAL_ESTATE.search(label):
        return "reit"
    if _INDEX_FUND.search(label):
        return "etf"
    if _FUND.search(label):
        return "fund"
    # A unit, like a bank's. An 11 with no name can be anything.
    if code.endswith("11") and label != code:
        return "stock"
    return "other"


# --- Reading ----------------------------------------------------------------


async def _people(session: AsyncSession, workspace_id: uuid.UUID) -> list[PayoutPerson]:
    return [
        PayoutPerson(
            user_id=user.id,
            name=(user.preferences or {}).get("display_name") or user.email.split("@")[0],
        )
        for _, user in await list_members(session, workspace_id)
    ]


async def _in_collection(
    session: AsyncSession,
    ctx: WorkspaceContext,
    collection_id: uuid.UUID,
    rows: list[Payout],
    assets: _Assets,
) -> list[Payout]:
    """The rows of the assets in the collection's wallets, as on the stock market
    page, plus those with no asset here of the people the collection is about.

    A position closed long ago is in no wallet. Its person counts when the
    collection has a wallet of theirs and, if it has accounts, one of those too:
    one person's connection can carry a wallet kept for another."""
    collection = await session.scalar(
        select(Collection).where(
            Collection.id == collection_id, Collection.workspace_id == ctx.id
        )
    )
    if collection is None:
        raise HTTPException(status_code=404, detail="Collection not found")
    wallet_ids = {group.id for group in collection.asset_groups}
    people = {group.user_id for group in collection.asset_groups}
    if collection.accounts:
        people &= {account.user_id for account in collection.accounts}
    kept = []
    for row in rows:
        wallets = assets.wallets_of(row)
        if wallets & wallet_ids if wallets else row.user_id in people:
            kept.append(row)
    return kept


async def list_payouts(
    session: AsyncSession, ctx: WorkspaceContext, collection_id: Optional[uuid.UUID] = None
) -> PayoutsRead:
    """The payouts of the workspace, or of one collection in it, newest first."""
    # Imported here: that module reads this one's rules on which asset paid.
    from app.services.payout_holdings import load_placement

    rows = (
        await session.scalars(
            select(Payout)
            .where(Payout.workspace_id == ctx.id, Payout.is_dismissed.is_(False))
            .order_by(Payout.date.desc(), Payout.code, Payout.id)
        )
    ).all()
    assets = await _load_assets(session, ctx.id)
    if collection_id is not None:
        rows = await _in_collection(session, ctx, collection_id, list(rows), assets)
    waiting = {row.id for row in rows if row.review == PENDING}
    placed = await load_placement(session, ctx.id)
    unsure = placed.unsure
    items = await _present(session, list(rows), assets, ctx.user.primary_currency)
    names = await wallet_names(session, ctx.id)
    for item in items:
        item.wallets = wallets_of([a for a, _ in placed.payers.get(item.id, [])], names)
    return PayoutsRead(
        primary_currency=ctx.user.primary_currency,
        people=await _people(session, ctx.id),
        items=[item for item in items if item.id not in waiting],
        to_review=[item for item in items if item.id in waiting],
        to_place=[item for item in items if item.id in unsure],
    )


async def wallet_names(session: AsyncSession, workspace_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = await session.execute(
        select(AssetGroup.id, AssetGroup.name).where(AssetGroup.workspace_id == workspace_id)
    )
    return {id_: name for id_, name in rows}


def wallets_of(assets: Iterable[Asset], names: dict[uuid.UUID, str]) -> list[str]:
    """The names of the wallets these assets are in, each once."""
    ids = {asset.group_id for asset in assets if asset.group_id is not None}
    return sorted({names[id_] for id_ in ids if id_ in names})


async def _present(
    session: AsyncSession, rows: list[Payout], assets: _Assets, primary: str
) -> list[PayoutRead]:
    # Funds change names and statements repeat the old one on old rows: every
    # row of a code reads with the newest.
    names: dict[str, tuple[date, str]] = {}
    for row in rows:
        if row.code not in names or row.date > names[row.code][0]:
            names[row.code] = (row.date, row.name)
    rates: dict[tuple[str, date], Optional[Decimal]] = {}
    items = []
    for row in rows:
        day = (row.currency, row.date)
        if day not in rates:
            # Stored rates only: opening the page never calls the rate provider.
            _, rates[day] = await convert_or_none(
                session, Decimal(1), row.currency, primary, row.date, allow_fetch=False
            )
        rate = rates[day]
        asset = assets.of(row)
        name = names[row.code][1]
        items.append(PayoutRead(
            id=row.id, user_id=row.user_id, date=row.date, kind=cast(PayoutKind, row.kind),
            code=row.code, name=name,
            asset_class=class_of(asset, row.code, name),
            asset_id=asset.id if asset else None,
            is_held=asset is not None and _is_held(asset),
            amount=row.amount, tax=row.tax, currency=row.currency,
            before_tax=(
                row.source == B3
                and row.kind == "interest"
                and _TAXED_TITLES.match(_text(row.name)) is not None
            ),
            amount_primary=(
                (row.amount * rate).quantize(Decimal("0.01")) if rate is not None else None
            ),
            quantity=row.quantity, unit_amount=row.unit_amount, institution=row.institution,
            notes=row.notes, source=cast(PayoutSource, row.source),
        ))
    return items


async def _read_one(session: AsyncSession, ctx: WorkspaceContext, row: Payout) -> PayoutRead:
    assets = await _load_assets(session, ctx.id)
    return (await _present(session, [row], assets, ctx.user.primary_currency))[0]


# --- Typing one in ----------------------------------------------------------


async def _commit(session: AsyncSession, ctx: WorkspaceContext) -> None:
    """Commit a change to payouts with what it does to the holdings' returns."""
    # Imported here: that module reads this one's rules on which asset paid.
    from app.services import payout_income_service

    await payout_income_service.refresh(session, ctx.id)
    await session.commit()


async def _require_member(session: AsyncSession, ctx: WorkspaceContext, user_id: uuid.UUID) -> None:
    if user_id not in {user.id for _, user in await list_members(session, ctx.id)}:
        raise HTTPException(status_code=404, detail="Member not found")


async def _apply(
    session: AsyncSession, ctx: WorkspaceContext, row: Payout, data: PayoutWrite
) -> None:
    if data.date > app_today():
        raise HTTPException(status_code=422, detail="Date cannot be in the future")
    asset = None
    if data.asset_id is not None:
        asset = await session.scalar(
            select(Asset).where(Asset.id == data.asset_id, Asset.workspace_id == ctx.id)
        )
        if asset is None:
            raise HTTPException(status_code=404, detail="Asset not found")
    elif data.code is None:
        raise HTTPException(status_code=422, detail="Choose an asset or type its code")

    user_id = data.user_id or (asset.user_id if asset is not None else ctx.user_id)
    # An asset can outlive its owner's membership; naming anyone else needs one.
    if asset is None or user_id != asset.user_id:
        await _require_member(session, ctx, user_id)
    row.user_id = user_id
    row.asset_id = asset.id if asset is not None else None
    row.code = asset_code(asset) if asset is not None else (data.code or "").upper()
    row.name = asset.name[:255] if asset is not None else row.code
    row.currency = data.currency or (
        asset.currency if asset is not None else ctx.user.primary_currency
    )
    row.date, row.kind = data.date, data.kind
    cent = Decimal("0.01")
    row.amount, row.tax = data.amount.quantize(cent), data.tax.quantize(cent)
    row.notes = data.notes


async def create_payout(
    session: AsyncSession, ctx: WorkspaceContext, data: PayoutWrite
) -> PayoutRead:
    row = Payout(id=uuid.uuid4(), workspace_id=ctx.id, source=MANUAL, is_dismissed=False)
    await _apply(session, ctx, row, data)
    session.add(row)
    await _commit(session, ctx)
    return await _read_one(session, ctx, row)


async def _get(session: AsyncSession, ctx: WorkspaceContext, payout_id: uuid.UUID) -> Payout:
    row = await session.scalar(
        select(Payout).where(
            Payout.id == payout_id, Payout.workspace_id == ctx.id, Payout.is_dismissed.is_(False)
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Payout not found")
    return row


async def update_payout(
    session: AsyncSession, ctx: WorkspaceContext, payout_id: uuid.UUID, data: PayoutWrite
) -> PayoutRead:
    row = await _get(session, ctx, payout_id)
    if row.source != MANUAL:
        raise HTTPException(status_code=409, detail="An imported payout can't be edited")
    await _apply(session, ctx, row, data)
    await _commit(session, ctx)
    return await _read_one(session, ctx, row)


async def confirm_payout(
    session: AsyncSession, ctx: WorkspaceContext, payout_id: uuid.UUID
) -> PayoutRead:
    """The person says a doubtful bank credit is a payout of its own (ADR F0052)."""
    row = await _get(session, ctx, payout_id)
    if row.review == PENDING:
        row.review = CONFIRMED
        await _commit(session, ctx)
    return await _read_one(session, ctx, row)


async def place_payout(
    session: AsyncSession, ctx: WorkspaceContext, payout_id: uuid.UUID, in_holding: bool
) -> PayoutRead:
    """The person says whether an imported payout is of the holding here or of
    units kept apart (ADR F0061). Either way it stays in the history."""
    row = await _get(session, ctx, payout_id)
    if row.source in (MANUAL, BANK):
        raise HTTPException(status_code=409, detail="Only an imported payout can be placed")
    row.review = IN_HOLDING if in_holding else NOT_IN_HOLDING
    await _commit(session, ctx)
    return await _read_one(session, ctx, row)


async def delete_payout(session: AsyncSession, ctx: WorkspaceContext, payout_id: uuid.UUID) -> None:
    row = await _get(session, ctx, payout_id)
    if row.source == MANUAL:
        await session.delete(row)
    else:
        row.is_dismissed = True
    await _commit(session, ctx)


# --- Importing --------------------------------------------------------------

_Key = tuple[str, date, str, str, Decimal]


def _key(source: str, row: StatementPayout | Payout) -> _Key:
    """What makes two rows the same payout.

    Not the quantity nor the broker: both are spelled differently from one
    statement to the next. Rows that share a key are told apart by how many
    there are: two brokers can pay the same amount of the same ticker."""
    return (source, row.date, row.kind, row.code, Decimal(row.amount).quantize(Decimal("0.01")))


@dataclass
class _Plan:
    files: list[PayoutFileRead]
    statements: list[Statement]
    new: list[tuple[str, StatementPayout]]
    existing: int
    # New row (by position in `new`) -> the typed payout it looks like.
    duplicates: dict[int, Payout]
    stored: list[Payout]


def _read_files(files: list[tuple[str, bytes]]) -> tuple[list[PayoutFileRead], list[Statement]]:
    read, statements = [], []
    for name, content in files:
        try:
            if len(content) > MAX_FILE_BYTES:
                raise StatementError("too_large")
            statement = read_statement(content)
        except StatementError as exc:
            read.append(PayoutFileRead(name=name, error=cast(FileError, exc.code)))
            continue
        statements.append(statement)
        read.append(PayoutFileRead(
            name=name, source=cast(PayoutSource, statement.source),
            first=statement.first, last=statement.last, payouts=len(statement.payouts),
        ))
    return read, statements


async def _plan(
    session: AsyncSession, ctx: WorkspaceContext, user_id: uuid.UUID, files: list[tuple[str, bytes]]
) -> _Plan:
    await _require_member(session, ctx, user_id)
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=413, detail="Too many files")
    read, statements = await asyncio.to_thread(_read_files, files)
    stored = list((
        await session.scalars(
            select(Payout).where(Payout.workspace_id == ctx.id, Payout.user_id == user_id)
        )
    ).all())

    have = Counter(_key(row.source, row) for row in stored if row.source != MANUAL)
    new: list[tuple[str, StatementPayout]] = []
    existing = 0
    for statement in statements:
        seen: Counter[_Key] = Counter()
        for payout in statement.payouts:
            key = _key(statement.source, payout)
            seen[key] += 1
            # A file repeats a row on purpose; two files only overlap.
            if seen[key] <= have[key]:
                existing += 1
                continue
            have[key] += 1
            new.append((statement.source, payout))

    typed = [row for row in stored if row.source == MANUAL]
    duplicates: dict[int, Payout] = {}
    for index, (_, payout) in enumerate(new):
        for row in typed:
            if (
                row.code.upper() == payout.code.upper()
                and row.currency == payout.currency
                and row.amount == payout.amount
                and abs(row.date - payout.date) <= _SAME_PAYOUT_DAYS
            ):
                duplicates[index] = row
                typed.remove(row)
                break
    return _Plan(read, statements, new, existing, duplicates, stored)


def _year_gaps(plan: _Plan) -> list[YearGap]:
    """Inter's monthly statement also says what the year paid: less than that
    recorded means a month is still to import."""
    latest: dict[int, Statement] = {}
    for statement in plan.statements:
        if statement.source != INTER_US or statement.last is None or statement.year_total is None:
            continue
        year = statement.last.year
        previous = latest.get(year)
        if previous is None or previous.last is None or statement.last > previous.last:
            latest[year] = statement
    gaps = []
    for year, statement in sorted(latest.items()):
        assert statement.last is not None and statement.year_total is not None
        recorded = sum(
            (
                row.amount
                for source, row in [
                    *((row.source, row) for row in plan.stored), *plan.new,
                ]
                if source == INTER_US and row.date.year == year and row.date <= statement.last
            ),
            Decimal("0"),
        ) + sum(
            (
                total
                for other in plan.statements
                if other.source == INTER_US and other.last is not None and other.last.year == year
                for _, total in other.unread.values()
            ),
            Decimal("0"),
        )
        if statement.year_total > recorded:
            gaps.append(
                YearGap(year=year, missing=statement.year_total - recorded, currency="USD")
            )
    return gaps


async def preview_import(
    session: AsyncSession, ctx: WorkspaceContext, user_id: uuid.UUID, files: list[tuple[str, bytes]]
) -> PayoutPreviewRead:
    plan = await _plan(session, ctx, user_id, files)
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for _, payout in plan.new:
        totals[payout.currency] += payout.amount
    unread: dict[str, tuple[int, Decimal]] = {}
    for statement in plan.statements:
        for kind, (count, total) in statement.unread.items():
            before = unread.get(kind, (0, Decimal("0")))
            unread[kind] = (before[0] + count, before[1] + total)
    return PayoutPreviewRead(
        files=plan.files,
        new_count=len(plan.new),
        existing_count=plan.existing,
        totals=[CurrencyTotal(currency=c, amount=a) for c, a in sorted(totals.items())],
        unread=[
            UnreadKind(kind=kind, count=count, total=total)
            for kind, (count, total) in sorted(unread.items())
        ],
        duplicates=[
            PossibleDuplicate(
                payout_id=row.id, code=row.code, date=row.date,
                amount=row.amount, currency=row.currency,
            )
            for row in plan.duplicates.values()
        ],
        year_gaps=_year_gaps(plan),
    )


async def import_payouts(
    session: AsyncSession,
    ctx: WorkspaceContext,
    user_id: uuid.UUID,
    files: list[tuple[str, bytes]],
    duplicates: DuplicateChoice,
) -> PayoutImportResult:
    # One import at a time per workspace: two at once would both see the same
    # rows as new.
    await session.execute(select(Workspace.id).where(Workspace.id == ctx.id).with_for_update())
    plan = await _plan(session, ctx, user_id, files)
    if not files or any(file.error for file in plan.files):
        raise HTTPException(status_code=422, detail="A file could not be read")

    import_id = uuid.uuid4()
    created = 0
    for index, (source, payout) in enumerate(plan.new):
        typed = plan.duplicates.get(index)
        if typed is not None and duplicates == "keep_manual":
            continue
        if typed is not None and duplicates == "replace_manual":
            await session.delete(typed)
        session.add(Payout(
            id=uuid.uuid4(), workspace_id=ctx.id, user_id=user_id, source=source,
            import_id=import_id, code=payout.code, name=payout.name, kind=payout.kind,
            date=payout.date, amount=payout.amount, tax=payout.tax, currency=payout.currency,
            quantity=payout.quantity, unit_amount=payout.unit_amount,
            institution=payout.institution, is_dismissed=False,
        ))
        created += 1
    await _commit(session, ctx)
    return PayoutImportResult(
        import_id=import_id if created else None, created=created, existing=plan.existing
    )


async def list_imports(session: AsyncSession, ctx: WorkspaceContext) -> list[PayoutImportRead]:
    rows = (
        await session.execute(
            select(
                Payout.import_id, Payout.user_id, Payout.source, func.min(Payout.created_at),
                func.min(Payout.date), func.max(Payout.date), func.count(),
            )
            .where(Payout.workspace_id == ctx.id, Payout.import_id.is_not(None))
            .group_by(Payout.import_id, Payout.user_id, Payout.source)
            .order_by(func.min(Payout.created_at).desc(), Payout.source)
        )
    ).all()
    return [
        PayoutImportRead(
            import_id=import_id, user_id=user_id, source=source, imported_on=at.date(),
            first=first, last=last, count=count,
        )
        for import_id, user_id, source, at, first, last, count in rows
    ]


async def undo_import(session: AsyncSession, ctx: WorkspaceContext, import_id: uuid.UUID) -> None:
    """Take back everything an upload wrote, what was deleted since included."""
    removed = await session.scalars(
        delete(Payout)
        .where(Payout.workspace_id == ctx.id, Payout.import_id == import_id)
        .returning(Payout.id)
    )
    if not removed.all():
        raise HTTPException(status_code=404, detail="Import not found")
    await _commit(session, ctx)
