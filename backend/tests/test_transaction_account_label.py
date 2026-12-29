"""The account and card of a transaction, as the assistant is told them (ADR F0048)."""
import uuid
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.account import Account
from app.models.account_card import AccountCard
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import WorkspaceMember
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY


@pytest.fixture
def add(session, test_workspace, test_user):
    """An account with one charge on it, named after `description`."""
    async def _add(description, name, *, user=None, ending=None, card=None, label=None, **values):
        account = Account(
            id=uuid.uuid4(), user_id=(user or test_user).id, workspace_id=test_workspace.id, name="BANK SA",
            display_name=name, type="credit_card" if card else "checking", balance=Decimal("0"), currency="BRL",
            masked_number=ending, **values,
        )
        session.add(account)
        await session.flush()
        if card:
            session.add(AccountCard(
                workspace_id=test_workspace.id, account_id=account.id, masked_number=card, label=label,
            ))
        session.add(Transaction(
            id=uuid.uuid4(), user_id=account.user_id, workspace_id=test_workspace.id, account_id=account.id,
            description=description, amount=Decimal("30"), currency="BRL", type="debit", date=app_today(),
            source="manual", card_masked_number=card,
        ))
        await session.commit()
        return account
    return _add


@pytest.fixture
async def ana(session, test_workspace, test_user):
    test_user.preferences = {**(test_user.preferences or {}), "display_name": "Bruno Lima"}
    user = User(
        id=uuid.uuid4(), email="ana@example.com", hashed_password="x", is_active=True, is_superuser=False,
        is_verified=True, preferences={"display_name": "Ana Souza"},
    )
    session.add(user)
    await session.flush()
    session.add(WorkspaceMember(id=uuid.uuid4(), workspace_id=test_workspace.id, user_id=user.id, role="editor"))
    await session.commit()
    return user


@pytest.fixture
def labels(session, test_user):
    async def _labels():
        ctx = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())
        result = await REGISTRY["list_transactions"].handler(session=session, ctx=ctx, limit=50)
        return {row["description"]: row["account_label"] for row in result["items"]}
    return _labels


async def test_accounts_of_the_same_name_carry_their_owner(add, ana, labels):
    await add("mine", "Violet", ending="2843", card="2843", label="Plastic")
    await add("hers", "Violet", user=ana, ending="6363", card="6363")
    await add("alone", "Win", ending="3617", card="5224", label="Virtual")
    found = await labels()
    assert found["mine"] == "Violet (Bruno) · Plastic"
    assert found["hers"] == "Violet (Ana) · 6363"
    assert found["alone"] == "Win · Virtual"


async def test_the_same_name_and_owner_are_told_apart_by_the_ending(add, ana, labels):
    await add("one", "XP", ending="1111")
    await add("two", "XP", ending="2222")
    await add("hers", "XP", user=ana, ending="3333")
    found = await labels()
    assert (found["one"], found["two"], found["hers"]) == ("XP (1111)", "XP (2222)", "XP (Ana)")


async def test_a_workspace_of_one_person_uses_the_ending(add, labels):
    await add("one", "XP", ending="1111")
    await add("two", "XP")
    found = await labels()
    assert (found["one"], found["two"]) == ("XP (1111)", "XP")


async def test_a_closed_account_does_not_make_a_name_repeated(add, ana, labels):
    await add("open", "Violet")
    closed = await add("closed", "Violet", user=ana, is_closed=True)
    found = await labels()
    assert closed.is_closed and found == {"open": "Violet", "closed": "Violet (Ana)"}


async def test_a_card_label_belongs_to_its_own_account(add, labels):
    await add("a", "One", card="1234", label="Mum")
    await add("b", "Two", card="1234")
    found = await labels()
    assert (found["a"], found["b"]) == ("One · Mum", "Two · 1234")


async def test_the_bank_name_is_used_without_a_name_of_ones_own(add, labels):
    await add("bank", None)
    assert (await labels())["bank"] == "BANK SA"
