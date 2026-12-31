"""Payouts (ADR F0012): the statements' readers, the import and typing one in.

Every name and amount here is made up."""

import io
import uuid
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from xml.sax.saxutils import escape

import pytest
from sqlalchemy import select

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_group import AssetGroup
from app.models.collection import Collection
from app.models.payout import Payout
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.services.payout_service import class_of
from app.services.payout_statements import StatementError, b3_code, parse_inter_us, read_statement

HEADER = [
    "Entrada/Saída", "Data", "Movimentação", "Produto", "Instituição",
    "Quantidade", "Preço unitário", "Valor da Operação",
]
FUND = "ABCD11 - FUNDO FICTICIO FII"


def credit(day: str, kind: str, product: str, value: str, side: str = "Credito") -> list[str]:
    return [side, day, kind, product, "CORRETORA X", "10", "1", value]


def xlsx(*rows: list[str], header: list[str] = HEADER) -> bytes:
    lines = []
    for number, row in enumerate([header, *rows], 1):
        cells = "".join(
            f'<c r="{"ABCDEFGH"[i]}{number}" t="inlineStr"><is><t>{escape(cell)}</t></is></c>'
            for i, cell in enumerate(row)
        )
        lines.append(f'<row r="{number}">{cells}</row>')
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as book:
        book.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
            '<sheet name="Movimentação" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        book.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        book.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{main}"><sheetData>{"".join(lines)}</sheetData></worksheet>',
        )
    return out.getvalue()


def us_text(period: str = "$7.00", year: str = "$20.00") -> str:
    return f"""Account Statement
March 01, 2026 - March 31, 2026
Custodian: DriveWealth, LLC
Dividend & Interest {period} {year}
Trade Date Settle Date Currency Activity Symbol / Description Quantity Price Amount
03/05/2026 03/05/2026 USD DIV XYZ - FICTIONAL TREASURY ETF - DIV: (0.5/sh)
record date 03/02/2026 0 0.0000 10.00
03/05/2026 03/05/2026 USD DIVNRA XYZ - FICTIONAL TREASURY ETF - TAX 0 0.0000 (3.00)
03/06/2026 03/07/2026 USD BUY XYZ - FICTIONAL TREASURY ETF 1 100.0000 (100.00)
"""


def pdf(text: str) -> bytes:
    lines = [
        "(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj T*"
        for line in text.splitlines()
    ]
    stream = ("BT /F1 8 Tf 12 TL 20 780 Td " + "\n".join(lines) + " ET").encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 900 800] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return out + (
        b"xref\n0 6\n0000000000 65535 f \n%strailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF"
        % (table, len(out))
    )


# --- The readers --------------------------------------------------------------


def test_b3_reads_income_and_leaves_the_rest():
    statement = read_statement(xlsx(
        credit("10/02/2026", "Rendimento", FUND + "  ", "12.5"),
        credit("11/02/2026", "Juros Sobre Capital Próprio", "WXYZ3 - EMPRESA FICTICIA", "R$ 1.234,56"),
        credit("12/02/2026", "Rendimento - Transferido", FUND, "12.5"),
        credit("12/02/2026", "Transferência - Liquidação", FUND, "900"),
        credit("13/02/2026", "Dividendo", FUND, "-"),
        credit("14/02/2026", "PAGAMENTO DE JUROS", "CDB - CDB123ABC - BANCO FICTICIO", "45.61", "Debito"),
        credit("15/02/2026", "Evento Novo", FUND, "7"),
    ))
    assert [(p.kind, p.code, p.amount) for p in statement.payouts] == [
        ("yield", "ABCD11", Decimal("12.50")),
        ("interest_on_equity", "WXYZ3", Decimal("1234.56")),
        ("interest", "CDB123ABC", Decimal("45.61")),
    ]
    assert statement.payouts[0].name == FUND
    assert (statement.first, statement.last) == (date(2026, 2, 10), date(2026, 2, 15))
    # Shown to the person instead of silently dropped.
    assert statement.unread == {"Evento Novo": (1, Decimal("7"))}


def test_b3_codes():
    assert b3_code("ABCD11 - X") == "ABCD11"
    assert b3_code("CRI - 24X0000001 - SECURITIZADORA") == "24X0000001"
    assert b3_code("Tesouro IPCA+ 2055") == "Tesouro IPCA+ 2055"


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"hello", "unknown_format"),
        (b"PK\x03\x04broken", "unreadable"),
        (b"%PDF-1.4 broken", "unreadable"),
        (xlsx(["1", "2"], header=["a", "b"]), "unknown_format"),
        (xlsx(credit("not a day", "Rendimento", FUND, "1")), "unreadable"),
        (pdf("Some other bank's statement"), "unknown_format"),
    ],
)
def test_files_that_are_refused(content: bytes, code: str):
    with pytest.raises(StatementError) as refused:
        read_statement(content)
    assert refused.value.code == code


def test_inter_us_takes_the_tax_from_the_dividend():
    statement = read_statement(pdf(us_text()))
    [payout] = statement.payouts
    assert (payout.date, payout.code, payout.currency) == (date(2026, 3, 5), "XYZ", "USD")
    assert (payout.amount, payout.tax) == (Decimal("7.00"), Decimal("3.00"))
    assert payout.unit_amount == Decimal("0.5")
    assert statement.year_total == Decimal("20.00")


def test_inter_us_refuses_rows_that_do_not_add_up():
    with pytest.raises(StatementError) as refused:
        parse_inter_us(us_text(period="$8.00"))
    assert refused.value.code == "total_mismatch"


@pytest.mark.parametrize(
    ("code", "name", "expected"),
    [
        ("CDB1", "CDB - CDB1 - BANCO", "fixed_income"),
        ("Tesouro Selic 2031", "Tesouro Selic 2031", "fixed_income"),
        ("ABCD11", FUND, "reit"),
        ("WXYZ3", "WXYZ3 - CONSTRUTORA DESENV. IMOBILIARIO", "stock"),
        ("WXYZ34", "WXYZ34 - FOREIGN CORP", "stock"),
        ("WXYZ11", "WXYZ11 - BANCO FICTICIO UNT", "stock"),
        ("WXYZ11", "WXYZ11", "other"),
    ],
)
def test_class_without_an_asset(code: str, name: str, expected: str):
    assert class_of(None, code, name) == expected


# --- Importing ----------------------------------------------------------------


async def send(client, headers, path, user_id, *contents: bytes, **form):
    return await client.post(
        f"/api/payouts/import{path}", headers=headers,
        data={"user_id": str(user_id), **form},
        files=[("files", (f"file{i}", content)) for i, content in enumerate(contents)],
    )


async def listed(client, headers) -> list[dict]:
    return (await client.get("/api/payouts", headers=headers)).json()["items"]


async def test_import_twice_adds_only_what_is_new(client, session, auth_headers, test_user):
    # Two brokers paying the same amount on one day is two payouts.
    twin = credit("10/02/2026", "Rendimento", FUND, "12.5")
    first = xlsx(twin, twin)
    preview = (await send(client, auth_headers, "/preview", test_user.id, first)).json()
    assert (preview["new_count"], preview["existing_count"]) == (2, 0)
    assert preview["totals"] == [{"currency": "BRL", "amount": "25.00"}]
    assert await listed(client, auth_headers) == []

    result = (await send(client, auth_headers, "", test_user.id, first)).json()
    assert (result["created"], result["existing"]) == (2, 0)

    # Next month's file overlaps, and spells the fund's new name.
    renamed = credit("10/02/2026", "Rendimento", "ABCD11 - NOVO NOME FII", "12.5")
    later = xlsx(renamed, renamed, credit("10/03/2026", "Rendimento", "ABCD11 - NOVO NOME FII", "13"))
    result = (await send(client, auth_headers, "", test_user.id, later)).json()
    assert (result["created"], result["existing"]) == (1, 2)
    items = await listed(client, auth_headers)
    assert len(items) == 3
    assert {item["name"] for item in items} == {"ABCD11 - NOVO NOME FII"}
    assert (await session.scalars(select(Transaction))).all() == []


async def test_taxed_titles_are_marked_before_tax(client, auth_headers, test_user):
    content = xlsx(
        credit("10/02/2026", "PAGAMENTO DE JUROS", "CDB - CDB1 - BANCO", "5"),
        credit("10/02/2026", "Juros", "Tesouro IPCA+ 2055", "5"),
        credit("10/02/2026", "PAGAMENTO DE JUROS", "LCA - 24X1 - BANCO", "5"),
        credit("10/02/2026", "Rendimento", FUND, "5"),
    )
    await send(client, auth_headers, "", test_user.id, content)
    marked = {item["code"] for item in await listed(client, auth_headers) if item["before_tax"]}
    assert marked == {"CDB1", "Tesouro IPCA+ 2055"}


async def test_two_overlapping_files_in_one_upload(client, auth_headers, test_user):
    row = credit("10/02/2026", "Rendimento", FUND, "12.5")
    result = await send(
        client, auth_headers, "", test_user.id,
        xlsx(row), xlsx(row, credit("11/02/2026", "Rendimento", FUND, "1")),
    )
    assert result.json()["created"] == 2


async def test_one_bad_file_stops_the_import(client, auth_headers, test_user):
    good = xlsx(credit("10/02/2026", "Rendimento", FUND, "12.5"))
    preview = (await send(client, auth_headers, "/preview", test_user.id, good, b"x")).json()
    assert [file["error"] for file in preview["files"]] == [None, "unknown_format"]
    refused = await send(client, auth_headers, "", test_user.id, good, b"x")
    assert refused.status_code == 422
    assert await listed(client, auth_headers) == []


async def test_deleted_import_row_stays_away_and_undo_takes_all(client, auth_headers, test_user):
    content = xlsx(
        credit("10/02/2026", "Rendimento", FUND, "12.5"),
        credit("11/02/2026", "Rendimento", FUND, "1"),
    )
    imported = (await send(client, auth_headers, "", test_user.id, content)).json()
    [newest, _] = await listed(client, auth_headers)
    assert (await client.delete(f"/api/payouts/{newest['id']}", headers=auth_headers)).status_code == 204
    again = (await send(client, auth_headers, "", test_user.id, content)).json()
    assert (again["created"], again["import_id"]) == (0, None)
    assert len(await listed(client, auth_headers)) == 1

    [log] = (await client.get("/api/payouts/imports", headers=auth_headers)).json()
    assert (log["import_id"], log["count"]) == (imported["import_id"], 2)
    path = f"/api/payouts/imports/{log['import_id']}"
    assert (await client.delete(path, headers=auth_headers)).status_code == 204
    assert (await client.delete(path, headers=auth_headers)).status_code == 404
    assert (await send(client, auth_headers, "", test_user.id, content)).json()["created"] == 2


@pytest.mark.parametrize(
    ("choice", "sources"),
    [("keep_manual", ["manual"]), ("replace_manual", ["b3"]), ("keep_both", ["b3", "manual"])],
)
async def test_typed_payout_found_in_a_statement(client, auth_headers, test_user, choice, sources):
    typed = await client.post("/api/payouts", headers=auth_headers, json={
        "code": "abcd11", "date": "2026-02-12", "amount": "12.50", "currency": "BRL",
    })
    assert typed.status_code == 201
    content = xlsx(credit("10/02/2026", "Rendimento", FUND, "12.5"))
    preview = (await send(client, auth_headers, "/preview", test_user.id, content)).json()
    assert [row["payout_id"] for row in preview["duplicates"]] == [typed.json()["id"]]
    await send(client, auth_headers, "", test_user.id, content, duplicates=choice)
    assert sorted(item["source"] for item in await listed(client, auth_headers)) == sources


async def test_inter_us_year_gap(client, auth_headers, test_user):
    preview = (await send(client, auth_headers, "/preview", test_user.id, pdf(us_text()))).json()
    assert preview["year_gaps"] == [{"year": 2026, "missing": "13.00", "currency": "USD"}]
    whole = pdf(us_text(year="$7.00"))
    preview = (await send(client, auth_headers, "/preview", test_user.id, whole)).json()
    assert preview["year_gaps"] == []


# --- Whose and which asset ----------------------------------------------------


@pytest.fixture
async def second_person(session, test_workspace) -> User:
    person = User(
        id=uuid.uuid4(), email="second@example.com", hashed_password="x",
        is_active=True, is_superuser=False, is_verified=True,
    )
    session.add(person)
    await session.flush()
    session.add(WorkspaceMember(
        id=uuid.uuid4(), workspace_id=test_workspace.id, user_id=person.id, role="editor",
    ))
    await session.commit()
    return person


async def add_asset(session, workspace, user, **fields) -> Asset:
    asset = Asset(**{
        "id": uuid.uuid4(), "workspace_id": workspace.id, "user_id": user.id, "name": "Fund",
        "type": "reit", "currency": "BRL", "units": Decimal("10"),
        "valuation_method": "market_price", **fields,
    })
    session.add(asset)
    await session.commit()
    return asset


async def test_a_payout_names_the_wallets_it_counts_in(
    client, session, auth_headers, test_user, test_workspace, second_person
):
    def wallet(user: User, name: str) -> AssetGroup:
        return AssetGroup(id=uuid.uuid4(), user_id=user.id, workspace_id=test_workspace.id, name=name)

    mine, other, theirs = (
        wallet(test_user, "Mine"), wallet(test_user, "Mine too"), wallet(second_person, "Theirs")
    )
    session.add_all([mine, other, theirs])
    await session.flush()
    bought = date(2026, 1, 5)
    for user, group in ((test_user, mine), (test_user, other), (second_person, theirs)):
        await add_asset(
            session, test_workspace, user, ticker="ABCD11.SA", group_id=group.id, purchase_date=bought
        )
    # The first one was paid before any purchase here, so it counts in no holding.
    content = xlsx(
        credit("10/12/2025", "Rendimento", FUND, "9"), credit("10/02/2026", "Rendimento", FUND, "12.5")
    )
    for user in (test_user, second_person):
        await send(client, auth_headers, "", user.id, content)
    found = {(i["user_id"], i["date"]): i["wallets"] for i in await listed(client, auth_headers)}
    assert found == {
        (str(test_user.id), "2026-02-10"): ["Mine", "Mine too"],
        (str(second_person.id), "2026-02-10"): ["Theirs"],
        (str(test_user.id), "2025-12-10"): [],
        (str(second_person.id), "2025-12-10"): [],
    }


async def test_one_persons_payout_is_not_the_others_asset(
    client, session, auth_headers, test_user, test_workspace, second_person
):
    theirs = await add_asset(session, test_workspace, second_person, ticker="ABCD11.SA")
    content = xlsx(credit("10/02/2026", "Rendimento", FUND, "12.5"))
    await send(client, auth_headers, "", test_user.id, content)
    [item] = await listed(client, auth_headers)
    assert (item["asset_id"], item["is_held"]) == (None, False)

    # The same statement for the other person is another payout, and finds it.
    assert (await send(client, auth_headers, "", second_person.id, content)).json()["created"] == 1
    mine = {item["user_id"]: item for item in await listed(client, auth_headers)}
    assert mine[str(second_person.id)]["asset_id"] == str(theirs.id)
    assert mine[str(second_person.id)]["is_held"] is True


async def test_bond_is_found_by_code_and_sold_one_is_not_held(
    client, session, auth_headers, test_user, test_workspace
):
    await add_asset(
        session, test_workspace, test_user, type="investment", units=None,
        external_metadata={"code": "24X0000001"}, sell_date=date(2026, 1, 1),
    )
    content = xlsx(credit("10/02/2026", "PAGAMENTO DE JUROS", "CRI - 24X0000001 - SEC", "5"))
    await send(client, auth_headers, "", test_user.id, content)
    [item] = await listed(client, auth_headers)
    assert item["asset_id"] is not None and item["is_held"] is False


async def test_collection_keeps_its_wallets_and_its_peoples_closed_positions(
    client, session, auth_headers, test_user, test_workspace, second_person
):
    other = second_person

    def wallet(user: User, name: str) -> AssetGroup:
        return AssetGroup(id=uuid.uuid4(), user_id=user.id, workspace_id=test_workspace.id, name=name)

    mine, left_out, kept_for_other = (wallet(test_user, name) for name in ("A", "B", "C"))
    theirs = wallet(other, "D")
    account = Account(
        id=uuid.uuid4(), user_id=other.id, workspace_id=test_workspace.id,
        name="Other's", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add_all([mine, left_out, kept_for_other, theirs, account])
    await session.flush()
    for ticker, group in (("AAAA11", mine), ("BBBB11", left_out), ("CCCC11", mine), ("CCCC11", left_out)):
        await add_asset(session, test_workspace, test_user, name=ticker, ticker=f"{ticker}.SA", group_id=group.id)

    async def collection(accounts: list[Account], wallets: list[AssetGroup]) -> str:
        row = Collection(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="One",
            accounts=accounts, asset_groups=wallets,
        )
        session.add(row)
        await session.commit()
        return str(row.id)

    only_wallet = await collection([], [mine])
    others = await collection([account], [kept_for_other, theirs])
    no_investments = await collection([account], [kept_for_other])

    codes = ("AAAA11", "BBBB11", "CCCC11", "GONE11")
    content = xlsx(*(credit("10/02/2026", "Rendimento", f"{code} - A FII", "5") for code in codes))
    await send(client, auth_headers, "", test_user.id, content)
    await send(client, auth_headers, "", other.id, xlsx(
        credit("11/02/2026", "Rendimento", "PAST11 - A FII", "5"),
        # The same ticker as someone else's holding is still the other's closed one.
        credit("11/02/2026", "Rendimento", "AAAA11 - A FII", "5"),
    ))

    async def seen(collection_id: str) -> set[tuple[str, str]]:
        response = await client.get(f"/api/payouts?collection_id={collection_id}", headers=auth_headers)
        assert response.status_code == 200
        return {(item["user_id"], item["code"]) for item in response.json()["items"]}

    me, them = str(test_user.id), str(other.id)
    assert await seen(only_wallet) == {(me, "AAAA11"), (me, "CCCC11"), (me, "GONE11")}
    # A wallet on my connection does not bring my closed positions to theirs.
    assert await seen(others) == {(them, "PAST11"), (them, "AAAA11")}
    assert await seen(no_investments) == set()
    assert len(await listed(client, auth_headers)) == 6
    missing = await client.get(f"/api/payouts?collection_id={uuid.uuid4()}", headers=auth_headers)
    assert missing.status_code == 404


async def test_import_for_someone_outside_is_refused(client, auth_headers):
    refused = await send(client, auth_headers, "", uuid.uuid4(), xlsx())
    assert refused.status_code == 404


# --- Typing one in ------------------------------------------------------------


async def test_typed_payout_lifecycle(client, session, auth_headers, test_user, test_workspace):
    asset = await add_asset(session, test_workspace, test_user, ticker="ABCD11.SA", name="My fund")
    body = {
        "asset_id": str(asset.id), "date": "2026-02-10", "kind": "yield",
        "amount": "10.50", "tax": "1.00", "notes": " extra ",
    }
    created = await client.post("/api/payouts", headers=auth_headers, json=body)
    assert created.status_code == 201
    payout = created.json()
    assert (payout["code"], payout["currency"], payout["notes"]) == ("ABCD11", "BRL", "extra")
    assert (payout["asset_class"], payout["source"], payout["is_held"]) == ("reit", "manual", True)

    path = f"/api/payouts/{payout['id']}"
    changed = await client.put(path, headers=auth_headers, json={**body, "amount": "11"})
    assert changed.json()["amount"] == "11.00"
    assert (await client.delete(path, headers=auth_headers)).status_code == 204
    assert (await session.scalars(select(Payout))).all() == []


@pytest.mark.parametrize(
    "change",
    [
        {"amount": "0"}, {"amount": "1.234"}, {"code": " "}, {"kind": "salary"},
        {"date": (app_today() + timedelta(days=2)).isoformat()},
    ],
)
async def test_typed_payout_is_validated(client, auth_headers, change):
    body = {"code": "ABCD11", "date": "2026-02-10", "amount": "1", **change}
    assert (await client.post("/api/payouts", headers=auth_headers, json=body)).status_code == 422


async def test_imported_payout_is_not_edited(client, auth_headers, test_user):
    content = xlsx(credit("10/02/2026", "Rendimento", FUND, "12.5"))
    await send(client, auth_headers, "", test_user.id, content)
    [item] = await listed(client, auth_headers)
    refused = await client.put(
        f"/api/payouts/{item['id']}", headers=auth_headers,
        json={"code": "ABCD11", "date": "2026-02-10", "amount": "1"},
    )
    assert refused.status_code == 409


async def test_viewer_reads_but_does_not_write(client, viewer_auth_headers, test_user):
    assert (await client.get("/api/payouts", headers=viewer_auth_headers)).status_code == 200
    content = xlsx(credit("10/02/2026", "Rendimento", FUND, "12.5"))
    refused = await send(client, viewer_auth_headers, "", test_user.id, content)
    assert refused.status_code == 403


async def test_another_workspaces_payout_is_out_of_reach(
    client, session, auth_headers, test_user
):
    from app.models.workspace import Workspace

    other = Workspace(id=uuid.uuid4(), name="Other", created_by_user_id=test_user.id)
    session.add(other)
    await session.flush()
    row = Payout(
        id=uuid.uuid4(), workspace_id=other.id, user_id=test_user.id, code="ABCD11", name="X",
        kind="yield", date=date(2026, 2, 10), amount=Decimal("1"), tax=Decimal("0"),
        currency="BRL", source="manual", is_dismissed=False,
    )
    session.add(row)
    await session.commit()
    assert await listed(client, auth_headers) == []
    assert (await client.delete(f"/api/payouts/{row.id}", headers=auth_headers)).status_code == 404
