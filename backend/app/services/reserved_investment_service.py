"""An account's reserved balances, counted as investments (ADR F0002).

ADR 0022 keeps a provider's reserved balances (Mercado Pago cofrinhos) out of
every total, because a reserve can be a judicial hold or a scheduled Pix, or
already sit inside the account's balance. When a writer says an account's
reserves are investments of their own, each one is mirrored here as a synced
asset in a wallet of its own, and it reaches net worth the way any synced
holding does: one value per day, archived (with a sale date) when the reserve
is gone.

The assets are built from the stored reserves (`account_reserved_balances`),
never from a provider payload, so an incomplete read that keeps the stored rows
(ADR 0022) keeps the assets too.
"""

import uuid
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.account_reserved_balance import AccountReservedBalance
from app.models.asset import Asset
from app.models.asset_group import AssetGroup
from app.models.asset_value import AssetValue
from app.models.bank_connection import BankConnection

# The `source` of the mirrored assets and their wallet. Not a provider's name,
# so a holdings sync (which reads its own provider's source) never archives or
# adopts them.
RESERVED_SOURCE = "reserved_balance"


class AccountNotFound(Exception):
    pass


class NotConnected(Exception):
    """Only a connected account has reserves to mirror."""


def _asset_key(account_id: uuid.UUID, reserve: AccountReservedBalance) -> str:
    return f"{account_id}:{reserve.id}"


def _account_prefix(account_id: uuid.UUID) -> str:
    return f"{account_id}:"


async def set_enabled(
    session: AsyncSession, workspace_id: uuid.UUID, account_id: uuid.UUID, enabled: bool
) -> Account:
    """Turn counting the account's reserves as investments on or off.

    On mirrors the stored reserves at once. Off removes the mirrored assets
    with their values and their wallet, so the account is back to how ADR 0022
    shows it: the reserves were never investments.
    """
    account = await session.scalar(
        select(Account).where(Account.id == account_id, Account.workspace_id == workspace_id)
    )
    if account is None:
        raise AccountNotFound()
    if enabled and account.connection_id is None:
        raise NotConnected()
    account.reserves_as_investments = enabled
    await mirror(session, account)
    await _refresh_connection_reserves(session, account)
    await session.commit()
    await session.refresh(account)
    return account


async def _refresh_connection_reserves(session: AsyncSession, account: Account) -> None:
    """Bring the assets of the connection's own reserves switch in line.

    A connection can count every reserve as an asset too (ADR 0093). This
    account's setting wins there, so switching it must add or archive those
    assets now, or its reserves would count twice until the next sync.
    """
    # connection_service imports this module.
    from app.services import connection_service

    if account.connection_id is None:
        return
    connection = await session.get(BankConnection, account.connection_id)
    if connection is None or not (connection.settings or {}).get("reserves_as_assets"):
        return
    await session.refresh(connection, with_for_update=True)
    if (connection.settings or {}).get("reserves_as_assets"):
        await connection_service._apply_reserves_as_assets(session, connection)


async def mirror(session: AsyncSession, account: Account) -> None:
    """Bring the account's mirrored assets in line with its stored reserves.

    Called when the setting changes and after each sync of the account's
    reserves. Does not commit.
    """
    if not account.reserves_as_investments:
        await _remove(session, account)
        return

    reserves = (
        await session.execute(
            select(AccountReservedBalance).where(AccountReservedBalance.account_id == account.id)
        )
    ).scalars().all()
    existing = {
        asset.external_id: asset
        for asset in (
            await session.execute(
                select(Asset).where(
                    Asset.workspace_id == account.workspace_id,
                    Asset.source == RESERVED_SOURCE,
                    Asset.external_id.startswith(_account_prefix(account.id), autoescape=True),
                )
            )
        ).scalars().all()
    }
    today = app_today()
    wallet: AssetGroup | None = None
    seen: set[str] = set()
    for reserve in reserves:
        key = _asset_key(account.id, reserve)
        asset = existing.get(key)
        if asset is None:
            # An empty reserve gets an asset once it holds money.
            if reserve.amount == 0:
                continue
            if wallet is None:
                wallet = await _wallet(session, account)
            asset = Asset(
                user_id=account.user_id,
                workspace_id=account.workspace_id,
                connection_id=account.connection_id,
                source=RESERVED_SOURCE,
                external_id=key,
                name=reserve.name or reserve.external_id,
                type="investment",
                currency=reserve.currency,
                valuation_method="manual",
                group_id=wallet.id,
            )
            session.add(asset)
            await session.flush()
        seen.add(key)
        asset.name = reserve.name or reserve.external_id
        if asset.is_archived:
            # The reserve is back under the same identity: held again.
            asset.is_archived = False
            asset.sell_date = None
        await _value_for_today(session, asset, reserve.amount, today)

    for key, asset in existing.items():
        if key not in seen and not asset.is_archived:
            # Gone from the provider: archived like a redeemed holding, the
            # sale date keeping the days it was held in past totals.
            asset.is_archived = True
            if asset.sell_date is None:
                asset.sell_date = today
    await session.flush()


async def _wallet(session: AsyncSession, account: Account) -> AssetGroup:
    """The account's wallet for its reserves, made on first use.

    Named after the account; a rename by the user is kept, since the wallet is
    found by its key.
    """
    key = str(account.id)
    wallet = await session.scalar(
        select(AssetGroup).where(
            AssetGroup.workspace_id == account.workspace_id,
            AssetGroup.source == RESERVED_SOURCE,
            AssetGroup.external_id == key,
        )
    )
    if wallet is not None:
        return wallet
    last = await session.scalar(
        select(func.max(AssetGroup.position)).where(
            AssetGroup.workspace_id == account.workspace_id
        )
    )
    wallet = AssetGroup(
        user_id=account.user_id,
        workspace_id=account.workspace_id,
        name=(account.display_name or account.name)[:100],
        source=RESERVED_SOURCE,
        external_id=key,
        connection_id=account.connection_id,
        institution_id=account.institution_id,
        position=(last if last is not None else -1) + 1,
    )
    session.add(wallet)
    await session.flush()
    return wallet


async def _value_for_today(
    session: AsyncSession, asset: Asset, amount: Decimal, today
) -> None:
    """One synced value per day; a second sync the same day replaces it."""
    row = await session.scalar(
        select(AssetValue).where(
            AssetValue.asset_id == asset.id,
            AssetValue.date == today,
            AssetValue.source == "sync",
        )
    )
    if row is not None:
        row.amount = amount
        return
    session.add(
        AssetValue(
            asset_id=asset.id,
            workspace_id=asset.workspace_id,
            amount=amount,
            date=today,
            source="sync",
        )
    )


async def _remove(session: AsyncSession, account: Account) -> None:
    asset_ids = (
        await session.execute(
            select(Asset.id).where(
                Asset.workspace_id == account.workspace_id,
                Asset.source == RESERVED_SOURCE,
                Asset.external_id.startswith(_account_prefix(account.id), autoescape=True),
            )
        )
    ).scalars().all()
    if asset_ids:
        await session.execute(delete(AssetValue).where(AssetValue.asset_id.in_(asset_ids)))
        await session.execute(delete(Asset).where(Asset.id.in_(asset_ids)))
    await session.execute(
        delete(AssetGroup).where(
            AssetGroup.workspace_id == account.workspace_id,
            AssetGroup.source == RESERVED_SOURCE,
            AssetGroup.external_id == str(account.id),
        )
    )
    await session.flush()
