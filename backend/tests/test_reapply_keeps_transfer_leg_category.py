"""Re-applying every rule never leaves a transfer leg without its category.

A rule may name an ignored category, which a transfer leg cannot take
(#1276). `apply_all_rules` used to clear the leg's category for that rule
first and then skip the write, so the leg ended up uncategorized.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.schemas.rule import RuleAction, RuleCondition, RuleCreate
from app.services.rule_service import apply_all_rules, create_rule


def _row(test_user, test_workspace, test_account, category_id, *, paired: bool) -> Transaction:
    return Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        account_id=test_account.id, description="PIX TO PARTNER",
        amount=Decimal("100.00"), date=date(2025, 3, 1), type="debit",
        source="sync", category_id=category_id,
        transfer_pair_id=uuid.uuid4() if paired else None, is_ignored=False,
    )


@pytest.mark.asyncio
async def test_reapply_keeps_a_transfer_legs_category_a_rule_cannot_set(
    session: AsyncSession, test_user, test_workspace, test_account, test_categories,
):
    ignored_category, earlier_category = test_categories[:2]
    ignored_category.is_ignored = True
    await session.commit()

    await create_rule(
        session, test_workspace.id, test_user.id,
        RuleCreate(
            name="Partner transfers",
            conditions=[RuleCondition(field="description", op="contains", value="PARTNER")],
            actions=[RuleAction(op="set_category", value=str(ignored_category.id))],
            priority=10,
            apply_to_existing=False,
        ),
    )
    leg = _row(test_user, test_workspace, test_account, earlier_category.id, paired=True)
    ordinary = _row(test_user, test_workspace, test_account, earlier_category.id, paired=False)
    session.add_all([leg, ordinary])
    await session.commit()

    await apply_all_rules(session, test_workspace.id)

    # The leg keeps what it had: the rule's category is the one it can't take.
    assert leg.category_id == earlier_category.id
    # Any other row still takes the rule's category.
    assert ordinary.category_id == ignored_category.id
