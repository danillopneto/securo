"""Which transaction a queued receipt paid for (ADR F0039).

Plain comparison of what was read with what the workspace holds; no model is
asked. The amount and the day say which transactions are possible, and the
shop's name or the card says whether the only one possible is really it.
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import and_, exists, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.purchase_item import PurchaseReceipt
from app.models.queued_receipt import QueuedReceipt
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.services.document_reader import to_decimal
from app.services.purchase_item_search import normalize_text

# A card purchase can post days after the receipt; a day or two before covers
# a misread date and a statement dated by the authorization.
DAYS_BEFORE, DAYS_AFTER = 3, 10
# What a search typed by the person looks through.
SEARCH_DAYS = 60
LIMIT = 8
_CENT = Decimal("0.01")

# Words many shops share, or that say how it was paid: one of them in both
# names proves nothing.
_COMMON = frozenset(
    """
    agencia armazem atacado auto bar bebidas brasil brazil cafe card carnes casa center central centro
    cia cartao com comercial comercio companhia compra conveniencia credito debito delivery distribuidora
    drogaria empresa empresas express farmacia filial food foods gourmet grupo hotel industria ifood
    internet lanchonete loja lojas ltda magazine market matriz mercado mercadopago mercearia mini
    nova novo online padaria pagamento pagamentos pagseguro paulo payment picpay pix pizzaria posto
    produtos restaurante sao santa santo servico servicos shop shopping store stone sumup super
    supermercado supermercados transferencia venda vendas
    """.split()
)
_MIN_WORD = 4
# A statement cuts a long name short, so a cut word still counts from here.
_MIN_CUT = 5


def _words(name: Optional[str]) -> list[str]:
    return [
        word for word in re.findall(r"[a-z0-9]+", normalize_text(name or "").lower())
        if len(word) >= _MIN_WORD and word not in _COMMON and not word.isdigit()
    ]


def _squeezed(name: Optional[str]) -> str:
    return "".join(re.findall(r"[a-z0-9]+", normalize_text(name or "").lower()))


def names_agree(merchant: Optional[str], *descriptions: Optional[str]) -> bool:
    """Whether a statement's text names this shop: a distinctive word of its
    name is there, whole, cut short, or run together with the others."""
    wanted = _words(merchant)
    for description in descriptions:
        if not description:
            continue
        whole = _squeezed(description)
        if whole and whole == _squeezed(merchant):
            return True
        for word in wanted:
            if len(word) >= _MIN_CUT and word in whole:
                return True
            for other in _words(description):
                if word == other or (len(other) >= _MIN_CUT and word.startswith(other)):
                    return True
    return False


@dataclass(frozen=True)
class Candidate:
    transaction: Transaction
    account: Account
    attachments: int
    has_items: bool
    confirmed: bool
    # Its amount is one installment of the receipt's total, not the total.
    installments: Optional[int] = None


def is_installment_of(transaction: Transaction, total: Optional[Decimal]) -> bool:
    """Whether this is the first installment of a purchase of `total`.

    The bank says how many there are and not what they add up to. Cents that
    don't divide go on one of them, so each is less than a cent per
    installment away from an equal share. One charged with interest is not."""
    count = transaction.total_installments
    if total is None or transaction.installment_number != 1 or not count or count < 2:
        return False
    return abs(transaction.amount * count - total) < _CENT * count * count


def day_of(receipt: QueuedReceipt) -> date:
    return receipt.purchased_on or receipt.created_at.date()


def _is_confirmed(receipt: QueuedReceipt, transaction: Transaction, account: Account) -> bool:
    # A card number that differs says nothing: a phone pays with a number of
    # its own, which is the one the receipt prints.
    if receipt.card_digits and receipt.card_digits in (transaction.card_masked_number, account.masked_number):
        return True
    return names_agree(
        receipt.merchant, transaction.description, transaction.original_description, transaction.payee
    )


async def find_candidates(
    session: AsyncSession, receipt: QueuedReceipt, *, search: Optional[str] = None
) -> list[Candidate]:
    """The transactions this receipt may belong to, the likeliest first.

    With `search`, what the person typed (a name or an amount) replaces the
    receipt's amount, and the days widen: how a purchase paid with two cards
    or with a tip on top is found.
    """
    day = day_of(receipt)
    query = (
        select(Transaction, Account)
        .join(Account, Account.id == Transaction.account_id)
        .where(
            Transaction.workspace_id == receipt.workspace_id,
            Transaction.is_ignored.is_(False),
            Transaction.source != "opening_balance",
            # A recurring item's expected row is not a purchase yet.
            not_(and_(Transaction.source == "recurring", Transaction.status == "pending")),
        )
    )
    text = (search or "").strip()
    if text:
        named = or_(*(
            column.icontains(text, autoescape=True)
            for column in (Transaction.description, Transaction.original_description, Transaction.payee)
        ))
        amount = to_decimal(text)
        query = query.where(
            or_(named, Transaction.amount == abs(amount)) if amount else named,
            Transaction.date.between(day - timedelta(days=SEARCH_DAYS), day + timedelta(days=SEARCH_DAYS)),
        )
    else:
        if receipt.total is None:
            return []
        other = QueuedReceipt.__table__.alias("other_receipt")
        # Only the first installment: the others are of later months, and the
        # receipt belongs with the purchase. `is_installment_of` has the last word.
        count = Transaction.total_installments
        first_installment = and_(
            Transaction.installment_number == 1,
            count > 1,
            func.abs(Transaction.amount * count - receipt.total) <= _CENT * count * count,
        )
        query = query.where(
            or_(Transaction.amount == receipt.total, first_installment),
            Transaction.type == ("credit" if receipt.kind == "refund" else "debit"),
            Transaction.date.between(day - timedelta(days=DAYS_BEFORE), day + timedelta(days=DAYS_AFTER)),
            # Two equal purchases, two receipts: one each.
            ~exists().where(
                other.c.transaction_id == Transaction.id,
                other.c.workspace_id == receipt.workspace_id,
                other.c.id != receipt.id,
            ),
        )
        if receipt.currency:
            query = query.where(Transaction.currency == receipt.currency)
    rows = (await session.execute(query.order_by(Transaction.date.desc(), Transaction.id).limit(50))).tuples().all()
    if not rows:
        return []
    ids = [transaction.id for transaction, _ in rows]
    files = await _counts(session, TransactionAttachment, receipt.workspace_id, ids)
    kept = await _counts(session, PurchaseReceipt, receipt.workspace_id, ids)
    found = [
        Candidate(
            transaction, account, files.get(transaction.id, 0), transaction.id in kept,
            _is_confirmed(receipt, transaction, account),
            transaction.total_installments
            if transaction.amount != receipt.total and is_installment_of(transaction, receipt.total) else None,
        )
        for transaction, account in rows
        if text or transaction.amount == receipt.total or is_installment_of(transaction, receipt.total)
    ]
    # An installment that fits by its amount alone never puts the whole total in doubt.
    if not text and any(c.installments is None for c in found):
        found = [c for c in found if c.installments is None or c.confirmed]
    found.sort(key=lambda c: (not c.confirmed, c.attachments > 0, abs((c.transaction.date - day).days)))
    return found


async def _counts(
    session: AsyncSession,
    model: type[TransactionAttachment] | type[PurchaseReceipt],
    workspace_id: uuid.UUID,
    transaction_ids: list[uuid.UUID],
) -> dict[uuid.UUID, int]:
    rows = await session.execute(
        select(model.transaction_id, func.count())
        .where(model.workspace_id == workspace_id, model.transaction_id.in_(transaction_ids))
        .group_by(model.transaction_id)
    )
    return dict(rows.tuples().all())


def verdict(receipt: QueuedReceipt, found: list[Candidate]) -> tuple[Optional[Candidate], Optional[str]]:
    """What to do with the candidates: link the one returned, or have a person
    decide for the reason returned, or (neither) keep waiting."""
    if receipt.total is None or receipt.purchased_on is None:
        return None, "unread"
    if not found:
        return None, None
    if len(found) > 1:
        return None, "several"
    [only] = found
    if not receipt.automatic:
        return None, "undone"
    if only.attachments or only.has_items:
        return None, "has_receipt"
    if not only.confirmed or only.transaction.transfer_pair_id is not None:
        return None, "unconfirmed"
    return only, None


def items_add_up(items: Optional[dict], total: Optional[Decimal]) -> bool:
    """Whether the lines, less discounts and plus charges, give the receipt's total."""
    if not items or total is None:
        return False
    lines = sum((Decimal(line["amount"]) for line in items["items"] if line["amount"] is not None), Decimal("0"))
    return lines - Decimal(items["discount"]) + Decimal(items["extra"]) == total
