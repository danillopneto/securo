"""The assistant answers for the collection active in the app (ADR F0038)."""
import uuid
from datetime import date
from decimal import Decimal

import jwt
import pytest
import pytest_asyncio
from starlette.requests import Request

import mcp_server.tools  # noqa: F401  (registers the tools)
from app.agents.mcp.auth import mint_token
from app.agents.mcp.client import BUILTIN_SERVER_NAME, MCPRegistry, ToolHandle
from app.agents.models.agent import Agent
from app.agents.providers.base import ChatChunk
from app.agents.runtime.executor import AgentExecutor
from app.agents.services import context_service, conversation_service
from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_group import AssetGroup
from app.models.collection import Collection
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace
from app.services.collection_scope import load_scope
from mcp_server.auth import CallContext, ToolAccessDenied, verify_request
from mcp_server.registry import REGISTRY, call_tool
from mcp_server.tools._collection import FOLLOWS_COLLECTION, WHOLE_WORKSPACE
from tests.test_agents_executor import _drain, _FakeMCP, _patch_provider, _ScriptedProvider

# Read tools with nothing a collection could narrow, or that name their row.
NOT_ABOUT_ACCOUNTS = {
    "get_account_summary", "get_group_balances", "get_market_overview", "get_price_history", "list_categories", "list_group_settlements", "list_groups",
    "list_payees", "list_routines", "list_rules", "list_transfer_candidates", "preview_rule",
    "get_supermarket_price_history", "read_routine_report", "search_knowledge_base", "search_supermarket_prices",
}


@pytest_asyncio.fixture
async def money(session, test_user, test_workspace):
    """Two accounts and two wallets; `mine` holds the first of each, `wallets` no account."""
    ws, today = test_workspace.id, date.today()

    def account(name, balance):
        return Account(id=uuid.uuid4(), user_id=test_user.id, workspace_id=ws, name=name, type="checking",
                       balance=Decimal(balance), currency="BRL")

    mine, other = account("Mine", "0"), account("Other", "0")
    wallet = AssetGroup(id=uuid.uuid4(), user_id=test_user.id, workspace_id=ws, name="Wallet")
    wallet_2 = AssetGroup(id=uuid.uuid4(), user_id=test_user.id, workspace_id=ws, name="Second")
    session.add_all([mine, other, wallet, wallet_2])
    await session.flush()
    for acc, spent, earned in ((mine, "30", "100"), (other, "700", "5000")):
        for amount, kind in ((spent, "debit"), (earned, "credit")):
            session.add(Transaction(
                id=uuid.uuid4(), user_id=test_user.id, workspace_id=ws, account_id=acc.id, currency="BRL",
                description=f"{acc.name} {kind}", amount=Decimal(amount), amount_primary=Decimal(amount),
                date=today, effective_date=today, type=kind, source="manual", status="posted",
            ))
        session.add(RecurringTransaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=ws, account_id=acc.id, currency="BRL",
            description=f"{acc.name} rent", amount=Decimal("10"), type="debit", frequency="monthly",
            start_date=today, next_occurrence=today,
        ))
    for name, group in (("Fund A", wallet), ("Fund B", wallet_2)):
        session.add(Asset(id=uuid.uuid4(), user_id=test_user.id, workspace_id=ws, name=name, type="other",
                          currency="BRL", group_id=group.id))
    both = Collection(id=uuid.uuid4(), user_id=test_user.id, workspace_id=ws, name="Household")
    both.accounts, both.asset_groups = [mine], [wallet]
    wallets = Collection(id=uuid.uuid4(), user_id=test_user.id, workspace_id=ws, name="Only wallets")
    wallets.accounts, wallets.asset_groups = [], [wallet]
    session.add_all([both, wallets])
    await session.commit()
    return {"mine": mine, "other": other, "both": both.id, "wallets": wallets.id}


@pytest.fixture
def ask(session, test_user, test_workspace):
    async def run(tool, collection_id=None, **arguments):
        ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, collection_id=collection_id)
        return await call_tool(session, ctx, tool, arguments)
    return run


def _names(result, key="description"):
    return {item[key] for item in result["items"]}


async def test_lists_hold_only_the_collections_rows(ask, money):
    assert _names(await ask("list_accounts", money["both"]), "name") == {"Mine"}
    assert _names(await ask("list_transactions", money["both"])) == {"Mine debit", "Mine credit"}
    assert _names(await ask("list_recurring_transactions", money["both"])) == {"Mine rent"}
    assert _names(await ask("list_assets", money["both"]), "name") == {"Fund A"}


async def test_totals_count_only_the_collection(ask, money):
    async def total(collection_id, tx_type):
        result = await ask("aggregate", collection_id, tx_type=tx_type)
        return sum(i["value"] for i in result["items"])

    assert await total(money["both"], "expense") == 30
    assert await total(money["both"], "income") == 100
    assert await total(None, "expense") == 730
    assert await total(None, "income") == 5100


async def test_a_collection_with_no_accounts_shows_nothing_never_everything(ask, money):
    for tool in ("list_accounts", "list_transactions", "list_recurring_transactions", "aggregate"):
        result = await ask(tool, money["wallets"])
        assert result["items"] == [], tool
        assert result["collection"]["applied"] is True, tool
    assert _names(await ask("list_assets", money["wallets"]), "name") == {"Fund A"}


@pytest.mark.parametrize("tool", ["get_net_worth", "get_income_expenses", "get_cash_flow", "get_dashboard_snapshot"])
async def test_the_reports_get_the_collections_accounts(ask, money, monkeypatch, tool):
    from app.services import dashboard_service, report_service

    seen = []

    async def fake(*args, **kwargs):
        seen.append(kwargs)
        return {}

    monkeypatch.setattr(report_service, "get_net_worth_report", fake)
    monkeypatch.setattr(report_service, "get_income_expenses_report", fake)
    monkeypatch.setattr(report_service, "get_cash_flow_report", fake)
    monkeypatch.setattr(dashboard_service, "get_summary", fake)
    result = await ask(tool, money["both"])
    assert result["collection"] == {"name": "Household", "applied": True}
    await ask(tool, money["wallets"])
    await ask(tool)
    assert [k["account_ids"] for k in seen] == [[money["mine"].id], [], None]
    if tool in ("get_net_worth", "get_dashboard_snapshot"):
        assert [len(k["asset_group_ids"] or []) for k in seen] == [1, 1, 0]


async def test_accounts_named_in_the_call_win_and_the_answer_says_so(ask, money):
    result = await ask("list_transactions", money["both"], account_ids=[str(money["other"].id)])
    assert _names(result) == {"Other debit", "Other credit"}
    assert result["collection"]["applied"] is False


async def test_a_tool_with_no_account_filter_says_it_covers_the_workspace(ask, money):
    result = await ask("list_goals", money["both"])
    assert result["collection"]["applied"] is False
    assert "whole workspace" in result["collection"]["note"]


async def test_without_a_collection_answers_are_as_before(ask, money):
    assert "collection" not in await ask("list_accounts")
    assert "collection" not in await ask("list_goals")
    assert "collection" not in await ask("list_categories", money["both"])


async def test_a_collection_that_is_gone_or_elsewhere_is_refused(session, ask, money, test_user):
    with pytest.raises(ToolAccessDenied):
        await ask("list_accounts", uuid.uuid4())
    elsewhere = Workspace(id=uuid.uuid4(), name="Elsewhere", created_by_user_id=test_user.id)
    session.add(elsewhere)
    await session.flush()
    foreign = Collection(id=uuid.uuid4(), user_id=test_user.id, workspace_id=elsewhere.id, name="Foreign")
    session.add(foreign)
    await session.commit()
    with pytest.raises(ToolAccessDenied):
        await ask("list_accounts", foreign.id)


def test_every_read_tool_says_how_it_treats_a_collection():
    read = {name for name, spec in REGISTRY.items() if not spec.is_proposal}
    assert read == FOLLOWS_COLLECTION | WHOLE_WORKSPACE | NOT_ABOUT_ACCOUNTS
    assert not FOLLOWS_COLLECTION & WHOLE_WORKSPACE


def test_the_token_carries_the_collection_to_the_built_in_server_only():
    collection_id = uuid.uuid4()
    token = mint_token(user_id=uuid.uuid4(), collection_id=collection_id)
    request = Request(scope={"type": "http", "headers": [(b"authorization", f"Bearer {token}".encode())]})
    assert verify_request(request).collection_id == collection_id

    def claims(server):
        minted = MCPRegistry._token_for(server, user_id=uuid.uuid4(), collection_id=collection_id)
        return jwt.decode(minted, options={"verify_signature": False})

    assert claims(BUILTIN_SERVER_NAME)["col_id"] == str(collection_id)
    assert "col_id" not in claims("notes")


async def test_the_executor_passes_the_collection_and_tells_the_model(session, test_user, test_workspace, money):
    agent = Agent(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Helper",
                  provider="openai", model="gpt-4o-mini")
    session.add(agent)
    await session.commit()
    conversation = await conversation_service.create_conversation(
        session, workspace_id=test_workspace.id, user_id=test_user.id, agent_id=agent.id, channel="web",
    )
    provider = _ScriptedProvider([
        [
            ChatChunk(type="tool_call_start", tool_call_id="t1", tool_name="securo__list_accounts"),
            ChatChunk(type="tool_call_args_delta", tool_call_id="t1", args_delta="{}"),
            ChatChunk(type="tool_call_end", tool_call_id="t1"),
            ChatChunk(type="finish", finish_reason="tool_calls"),
        ],
        [ChatChunk(type="text_delta", text="Done."), ChatChunk(type="finish", finish_reason="stop")],
    ])
    mcp = _FakeMCP(tools=[ToolHandle(server="securo", name="list_accounts", description="d", parameters={"type": "object"})])
    scope = await load_scope(session, test_workspace.id, money["both"])
    with _patch_provider(provider):
        await _drain(
            AgentExecutor(mcp=mcp), session=session, agent=agent, user_id=test_user.id,
            workspace_id=test_workspace.id, conversation_id=conversation.id, user_message="How much?",
            collection=scope,
        )
    assert mcp.collection_ids == [money["both"]]
    system = "\n".join(m.content or "" for m in provider.requests[0] if m.role == "system")
    assert "Active collection" in system and "Household" in system


async def test_the_primer_lists_only_the_collections_accounts(session, test_user, test_workspace, money):
    user = await session.get(User, test_user.id)
    primer = await context_service.build_context_primer(
        session, user, workspace_id=test_workspace.id, account_ids={money["mine"].id},
    )
    assert "Mine (checking" in primer
    assert "Other (checking" not in primer


async def test_the_chat_refuses_a_collection_that_is_gone(client, auth_headers, session, test_user, test_workspace):
    agent = Agent(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Helper",
                  provider="openai", model="gpt-4o-mini")
    session.add(agent)
    await session.commit()
    response = await client.post(
        f"/api/agents/{agent.id}/chat", headers=auth_headers,
        json={"content": "hi", "collection_id": str(uuid.uuid4())},
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Collection not found"
