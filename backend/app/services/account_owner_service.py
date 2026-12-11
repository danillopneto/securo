"""Who created each account, by first name, so a shared workspace can tell
"Nubank (Ana)" from "Nubank (Bruno)" without anyone renaming the accounts.

The name is the creator's (`Account.user_id`): for a connected account, the
person who made the connection. It is only offered when the workspace has
more than one member, so a workspace used by one person reads as before.
"""

import uuid
from typing import Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.workspace import WorkspaceMember


def first_name(display_name: Optional[str], email: Optional[str]) -> Optional[str]:
    """The first word of the name the person chose, else their email's local
    part. None when neither gives anything."""
    if display_name and display_name.strip():
        return display_name.strip().split()[0]
    if email:
        local = email.split("@", 1)[0].strip()
        return local or None
    return None


async def owner_first_names(
    session: AsyncSession, workspace_id: uuid.UUID, user_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """First name of each account creator in `user_ids`, keyed by user id.

    Empty when the workspace has a single member. Looked up by user id, not
    by membership, so an account shared in from another workspace is still
    named after the person who created it.
    """
    wanted = set(user_ids)
    if not wanted:
        return {}
    member_count = await session.scalar(
        select(func.count())
        .select_from(WorkspaceMember)
        .where(WorkspaceMember.workspace_id == workspace_id)
    )
    if (member_count or 0) < 2:
        return {}
    # Two queries rather than a JOIN, as in workspace_service.list_members:
    # the users table's GUID type and our native UUIDs don't join on SQLite.
    users = await session.execute(select(User).where(User.id.in_(wanted)))
    names: dict[uuid.UUID, str] = {}
    for user in users.scalars().all():
        name = first_name(user.display_name, user.email)
        if name:
            names[user.id] = name
    return names
