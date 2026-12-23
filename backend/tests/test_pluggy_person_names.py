"""Fork: a Pix counterparty named only in the description, and people's names
in Pascal Case (``app/providers/pluggy_person_names.py``)."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.models.user import User
from app.providers.pluggy import PluggyProvider
from app.providers.pluggy_person_names import pascal_case_name, pix_description_payee
from app.services.connection_service import _refresh_provider_values
from app.services.payee_service import get_or_create_payee

CPF = "12345678909"


@pytest.mark.parametrize(
    ("description", "txn_type", "expected"),
    [
        ("Pix enviado Patricia Teste Silva", "debit", "Patricia Teste Silva"),
        ("Pix enviado  - Caroline Teste", "debit", "Caroline Teste"),
        ("Pix enviado por Whatsapp GIRLENE TESTE", "debit", "GIRLENE TESTE"),
        ("Pagamento de Pix QR Code Bruna De Teste", "debit", "Bruna De Teste"),
        ("PIX ENVIADO   MARIA   TESTE ", "debit", "MARIA TESTE"),
        ("Pix recebido MARIA JOSE TESTE", "credit", "MARIA JOSE TESTE"),
    ],
)
def test_reads_the_name_after_the_pix_lead(description, txn_type, expected):
    assert pix_description_payee(description, txn_type) == expected


@pytest.mark.parametrize(
    ("description", "txn_type"),
    [
        # The other direction names someone else.
        ("Pix recebido MARIA TESTE", "debit"),
        ("Pix enviado MARIA TESTE", "credit"),
        # A lead with nothing after it, or a code instead of a name.
        ("Pix enviado", "debit"),
        ("Pix enviado 12345678909", "debit"),
        ("PIX ENVIADO - Cp :12345678-NAME", "debit"),
        # A shop that starts with the word, and other statement lines.
        ("PIX BURGER", "debit"),
        ("Cancelamento de Pix recebido MARIA TESTE", "debit"),
        (None, "debit"),
    ],
)
def test_leaves_other_lines_alone(description, txn_type):
    assert pix_description_payee(description, txn_type) is None


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("ROBSON FRANCO DE OLIVEIRA", "Robson Franco De Oliveira"),
        ("josé junior rimar câmara", "José Junior Rimar Câmara"),
        ("  THAÍS   CIDÁLIA ", "Thaís Cidália"),
        ("ANA D'ÁVILA SANTOS-LIMA", "Ana D'Ávila Santos-Lima"),
    ],
)
def test_pascal_case_name(name, expected):
    assert pascal_case_name(name) == expected


def _pix(description: str, document: dict, name=None) -> dict:
    receiver: dict = {"documentNumber": document}
    if name is not None:
        receiver["name"] = name
    return {
        "id": "pluggy-pix-1",
        "description": description,
        "amount": -50.0,
        "date": "2026-03-02T00:00:00.000Z",
        "type": "DEBIT",
        "status": "POSTED",
        "operationType": "PIX",
        "paymentData": {"paymentMethod": "PIX", "receiver": receiver},
    }


def test_pix_with_only_a_cpf_takes_the_description_name_in_pascal_case():
    txn = _pix("Pix enviado  - JOÃO DA SILVA TESTE", {"type": "CPF", "value": "123.456.789-09"})

    choice = PluggyProvider._choose_payee(txn, "debit")

    assert choice.name == "João Da Silva Teste"
    assert (choice.tax_id_kind, choice.tax_id_value) == ("cpf", "123.456.789-09")
    # A row synced before held the bare document.
    assert choice.legacy_aliases == ("123.456.789-09",)


def test_bank_name_of_a_person_is_pascal_cased_and_keeps_its_old_spelling_as_alias():
    txn = _pix("Pix enviado", {"type": "CPF", "value": CPF}, name="MARIA TESTE")

    choice = PluggyProvider._choose_payee(txn, "debit")

    assert choice.name == "Maria Teste"
    assert choice.legacy_aliases == ("MARIA TESTE",)


def test_company_name_keeps_its_spelling():
    txn = _pix("Pix enviado", {"type": "CNPJ", "value": "11.222.333/0001-81"}, name="ACME LTDA")

    assert PluggyProvider._choose_payee(txn, "debit").name == "ACME LTDA"


def test_bare_cpf_without_any_name_stays_the_document():
    txn = _pix("Pix enviado", {"type": "CPF", "value": "123.456.789-09"})

    assert PluggyProvider._choose_payee(txn, "debit").name == "123.456.789-09"


@pytest.mark.asyncio
async def test_resync_of_a_row_stored_in_upper_case_keeps_its_payee(
    session: AsyncSession, test_user: User, test_account: Account
):
    """A row synced before names were Pascal Cased keeps the payee it has."""
    raw = _pix("Pix enviado", {"type": "CPF", "value": CPF}, name="MARIA TESTE")
    payee = await get_or_create_payee(
        session, test_user.id, "MARIA TESTE", workspace_id=test_account.workspace_id,
        tax_id_kind="cpf", tax_id_value=CPF,
    )
    row = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_account.workspace_id,
        account_id=test_account.id, external_id=raw["id"], description=raw["description"],
        amount=Decimal("-50.00"), currency="BRL", date=date(2026, 3, 2), type="debit",
        source="sync", payee="MARIA TESTE", payee_id=payee.id, raw_data=raw,
    )
    session.add(row)
    await session.flush()

    provider = PluggyProvider()
    await _refresh_provider_values(
        session, provider, row, provider._parse_transaction(raw, "auto"),
        payee_source="auto", account_currency="BRL", user_currency="BRL",
    )

    assert row.payee_id == payee.id
