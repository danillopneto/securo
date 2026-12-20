"""A rule on the last four digits of the card that made a charge (ADR F0017).

One credit card account carries the holder's card and its additional and
virtual cards; each synced charge keeps the card it came from in
``card_masked_number``. A rule on it sends, say, everything bought on the
mother's additional card to her category.
"""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.rule_engine import evaluate_conditions


def _tx(card):
    return SimpleNamespace(
        amount=Decimal("22.00"), type="debit", date=date(2026, 12, 15), card_masked_number=card
    )


@pytest.mark.parametrize(
    ("op", "value", "card", "expected"),
    [
        ("equals", "6942", "6942", True),
        ("equals", "6942", "2843", False),
        ("ends_with", "942", "6942", True),
        ("not_equals", "6942", "2843", True),
        ("not_equals", "6942", "6942", False),
        # A charge no card is named on never matches, not even a negation:
        # a debit-account purchase is not "a card other than 6942".
        ("not_equals", "6942", None, False),
        ("not_contains", "6942", "", False),
        ("equals", "6942", None, False),
    ],
)
def test_the_engine_reads_the_card(op, value, card, expected):
    rule = [{"field": "card_masked_number", "op": op, "value": value}]
    assert evaluate_conditions("and", rule, _tx(card)) is expected


async def _card_with_charges(session, user, workspace) -> tuple[Transaction, Transaction]:
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Ultravioleta",
        type="credit_card", balance=Decimal("0"), currency="BRL",
    )
    mine, hers = (
        Transaction(
            id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id,
            description="Supermercado Globo", amount=Decimal(amount), date=date(2026, 12, day),
            type="debit", source="sync", card_masked_number=card,
            created_at=datetime.now(timezone.utc),
        )
        for card, amount, day in (("2843", "40.00", 12), ("6942", "22.00", 15))
    )
    session.add_all([account, mine, hers])
    await session.commit()
    return mine, hers


def _rule(category_id, op="equals") -> dict:
    return {
        "name": "Contas da Mãe",
        "conditions_op": "and",
        "conditions": [{"field": "card_masked_number", "op": op, "value": "6942"}],
        "actions": [{"op": "set_category", "value": str(category_id)}],
        "priority": -3,
        "is_active": True,
    }


async def test_a_card_rule_is_previewed_and_applied_to_that_card_only(
    client: AsyncClient, auth_headers, session: AsyncSession,
    test_user, test_workspace, test_categories,
):
    mine, hers = await _card_with_charges(session, test_user, test_workspace)
    category = test_categories[1]
    rule = _rule(category.id)

    preview = await client.post(
        "/api/rules/preview",
        json={k: rule[k] for k in ("conditions_op", "conditions", "actions")},
        headers=auth_headers,
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["matched"] == 1
    assert preview.json()["sample"][0]["id"] == str(hers.id)

    created = await client.post("/api/rules", json=rule, headers=auth_headers)
    assert created.status_code == 201, created.text
    assert created.json()["applied_count"] == 1

    await session.refresh(mine)
    await session.refresh(hers)
    assert hers.category_id == category.id
    assert mine.category_id is None


@pytest.mark.parametrize("op", ["gt", "lte"])
async def test_a_card_is_compared_as_text_only(
    client: AsyncClient, auth_headers, test_categories, op
):
    response = await client.post(
        "/api/rules", json=_rule(test_categories[1].id, op), headers=auth_headers
    )
    assert response.status_code in (400, 422), response.text
    assert "card_masked_number" in response.text
