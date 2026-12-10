"""A member's own view of an account: counted normally, or only tracked (ADR F0001).

Personal, not workspace data: it changes what one member's totals include and
nothing anyone else sees. So any member may set it, viewers included, but not
in a workspace that is held from writes (ADR 0052, ADR 0059, ADR 0060), since
it is still a row stored there.
"""
import uuid
from typing import Optional

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_view_preference import ACCOUNT_VIEW_MODES, AccountViewPreference
from app.models.bank_connection import BankConnection


class AccountNotFound(LookupError):
    pass


async def _account_in_workspace(
    session: AsyncSession, workspace_id: uuid.UUID, account_id: uuid.UUID
) -> Optional[Account]:
    # Same reach as the account list: the workspace's own accounts and those
    # of its connections.
    result = await session.execute(
        select(Account)
        .outerjoin(BankConnection, Account.connection_id == BankConnection.id)
        .where(
            Account.id == account_id,
            or_(
                Account.workspace_id == workspace_id,
                BankConnection.workspace_id == workspace_id,
            ),
        )
    )
    return result.scalars().first()


async def set_mode(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    account_id: uuid.UUID,
    mode: Optional[str],
) -> Optional[str]:
    """Set how `user_id` sees the account; None puts it back to normal.

    Returns the mode now in effect. Raises `AccountNotFound` for an account
    outside the workspace and `ValueError` for an unknown mode.
    """
    if mode is not None and mode not in ACCOUNT_VIEW_MODES:
        raise ValueError(f"Unknown account view mode: {mode}")
    if await _account_in_workspace(session, workspace_id, account_id) is None:
        raise AccountNotFound(str(account_id))

    existing = (
        await session.execute(
            select(AccountViewPreference).where(
                AccountViewPreference.user_id == user_id,
                AccountViewPreference.account_id == account_id,
            )
        )
    ).scalars().first()

    if mode is None:
        if existing is not None:
            await session.execute(
                delete(AccountViewPreference).where(AccountViewPreference.id == existing.id)
            )
            await session.commit()
        return None

    if existing is None:
        session.add(
            AccountViewPreference(
                workspace_id=workspace_id,
                user_id=user_id,
                account_id=account_id,
                mode=mode,
            )
        )
    else:
        existing.mode = mode
    await session.commit()
    return mode
