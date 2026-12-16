"""Read payouts out of the statements people download (ADR F0012).

Two formats: the B3 investor area's "Movimentação" spreadsheet and the monthly
PDF of Inter's US account (DriveWealth). Pure functions: bytes in, rows out.
"""

import io
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from app.services.import_service import _xlsx_extract_rows

_CENT = Decimal("0.01")
_UNIT = Decimal("0.00000001")
_MAX_AMOUNT = Decimal("10000000000000")
_MAX_PAGES = 100

B3 = "b3"
INTER_US = "inter_us"


class StatementError(Exception):
    """A file that can't be read whole. `code` is a schema `FileError`."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class StatementPayout:
    date: date
    kind: str
    code: str
    name: str
    amount: Decimal
    currency: str
    tax: Decimal = Decimal("0")
    quantity: Optional[Decimal] = None
    unit_amount: Optional[Decimal] = None
    institution: Optional[str] = None


@dataclass
class Statement:
    source: str
    payouts: list[StatementPayout]
    first: Optional[date] = None
    last: Optional[date] = None
    # Kind as the file spells it -> (rows, money), for what was not understood.
    unread: dict[str, tuple[int, Decimal]] = field(default_factory=dict)
    # Inter: what the statement says the year paid so far.
    year_total: Optional[Decimal] = None


def _fold(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).lower().split())


def read_statement(content: bytes) -> Statement:
    if content.startswith(b"%PDF"):
        return _read_inter_us(content)
    if content.startswith(b"PK"):
        return _read_b3(content)
    raise StatementError("unknown_format")


# --- B3 -------------------------------------------------------------------

_B3_COLUMNS = (
    "entrada/saida", "data", "movimentacao", "produto", "instituicao",
    "quantidade", "preco unitario", "valor da operacao",
)

# Paid into the account: only the credit side is income.
_B3_CREDITS = {
    "rendimento": "yield",
    "dividendo": "dividend",
    "juros sobre capital proprio": "interest_on_equity",
    "juros": "interest",
    "leilao de fracao": "fraction",
    "reembolso": "reimbursement",
}
# Bonds' registrar rows: the money reaches the holder on either side. It files
# some interest payments under "Debito", as it does a title that matures.
_B3_BONDS = {
    "pagamento de juros": "interest",
    "pagamento de premio/rendimentos": "interest",
}
# Purchases, sales, custody moves and principal coming back: known, not income.
_B3_NOT_INCOME = {
    "transferencia - liquidacao", "transferencia", "compra", "venda", "compra / venda",
    "compra/venda", "compra/venda definitiva/cessao", "aplicacao", "resgate antecipado",
    "resgate antecipado/", "vencimento", "vencimento/resgate saldo em conta",
    "transferencia sem financeiro", "saida/entr. cust-transf s/fin", "retirada de custodia",
    "emprestimo", "atualizacao", "desdobro", "grupamento", "bonificacao em ativos",
    "fracao em ativos", "cobranca de taxa semestral", "direito de subscricao",
    "direitos de subscricao - exercido", "direitos de subscricao - nao exercido",
    "direito sobras de subscricao", "direito sobras de subscricao - nao exercido",
    "recibo de subscricao", "solicitacao de subscricao", "cessao de direitos",
    "cessao de direitos - solicitada",
}
# "CDB - CDB4247GC9V - BANCO BMG": the title's code is its identity.
_BOND = re.compile(r"^(CDB|RDB|LCI|LCA|LCD|LIG|LC|LF|CRI|CRA|DEB|COE)\s+-\s+(\S+)")
_TICKER = re.compile(r"^([A-Z0-9]{4}\d{1,2})(?:\s+-|$)")


def _b3_number(text: str) -> Optional[Decimal]:
    text = text.strip().replace("R$", "").strip()
    if text in ("", "-"):
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() and abs(number) < _MAX_AMOUNT else None


def _b3_date(text: str) -> Optional[date]:
    for pattern in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), pattern).date()
        except ValueError:
            continue
    return None


def b3_code(product: str) -> str:
    bond = _BOND.match(product)
    if bond:
        return bond.group(2)
    ticker = _TICKER.match(product)
    return ticker.group(1) if ticker else product


def _read_b3(content: bytes) -> Statement:
    try:
        rows = _xlsx_extract_rows(content)
    except Exception as exc:  # a damaged archive or sheet raises whatever its part raises
        raise StatementError("unreadable") from exc
    header = [_fold(cell) for cell in rows[0]] if rows else []
    if any(column not in header for column in _B3_COLUMNS):
        raise StatementError("unknown_format")
    at = [header.index(column) for column in _B3_COLUMNS]

    payouts: list[StatementPayout] = []
    unread: dict[str, tuple[int, Decimal]] = {}
    days: list[date] = []
    for row in rows[1:]:
        side, day_text, movement, product, institution, quantity, unit, value = (
            " ".join(row[i].split()) if i < len(row) else "" for i in at
        )
        if not movement:
            continue
        day = _b3_date(day_text)
        if day is None:
            raise StatementError("unreadable")
        days.append(day)
        name = _fold(movement)
        # Moving custody lists a payout still to come as leaving one broker and
        # entering the other; the payment itself has its own row.
        if name in _B3_NOT_INCOME or name.endswith("- transferido"):
            continue
        amount = _b3_number(value)
        if amount is None or amount == 0:
            continue
        kind = _B3_BONDS.get(name)
        if kind is None and _fold(side) == "credito":
            kind = _B3_CREDITS.get(name)
        if kind is None or amount < 0 or not product:
            count, total = unread.get(movement, (0, Decimal("0")))
            unread[movement] = (count + 1, total + amount)
            continue
        units, per_unit = _b3_number(quantity), _b3_number(unit)
        payouts.append(StatementPayout(
            date=day,
            kind=kind,
            code=b3_code(product)[:255],
            name=product[:255],
            amount=amount.quantize(_CENT),
            currency="BRL",
            quantity=units.quantize(_UNIT) if units else None,
            unit_amount=per_unit.quantize(_UNIT) if per_unit else None,
            institution=institution[:255] or None,
        ))
    return Statement(
        source=B3, payouts=payouts, unread=unread,
        first=min(days, default=None), last=max(days, default=None),
    )


# --- Inter, US account ------------------------------------------------------

_US_DAY = r"\d{2}/\d{2}/\d{4}"
_US_ROW = re.compile(
    rf"^({_US_DAY}) ({_US_DAY}) ([A-Z]{{3}}) ([A-Z]+) (.+?) (-?[\d,.]+) (-?[\d,.]+) "
    r"(\(?-?\$?[\d,]*\.\d{2}\)?)$"
)
_US_PERIOD = re.compile(
    r"([A-Z][a-z]+ \d{2}, \d{4}) - ([A-Z][a-z]+ \d{2}, \d{4})"
)
_US_SUMMARY = re.compile(r"Dividend & Interest\s+(\(?\$?[\d,.]+\)?)\s+(\(?\$?[\d,.]+\)?)")
_US_PER_SHARE = re.compile(r"\(([\d.]+)/sh\)")
# Interest on idle cash: in the statement's "Dividend & Interest", but no investment paid it.
_US_INTEREST = re.compile(r"INT")


def _us_money(text: str) -> Decimal:
    negative = text.startswith("(") or "-" in text
    number = Decimal(re.sub(r"[^\d.]", "", text))
    return -number if negative else number


def _us_date(text: str) -> date:
    return datetime.strptime(text, "%m/%d/%Y").date()


def _us_rows(text: str) -> list[re.Match[str]]:
    """The activity rows. A long description breaks a row over several lines."""
    found: list[re.Match[str]] = []
    pending = ""
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if re.match(rf"^{_US_DAY} {_US_DAY} ", line):
            pending = line
        elif pending and not line.startswith("Page "):
            pending = f"{pending} {line}"
        else:
            pending = ""
            continue
        match = _US_ROW.match(pending)
        if match:
            found.append(match)
            pending = ""
        elif len(pending) > 600:
            pending = ""
    return found


def _read_inter_us(content: bytes) -> Statement:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(content))
        # Many statements are "encrypted" with an empty password.
        if reader.is_encrypted and not reader.decrypt(""):
            raise StatementError("unreadable")
        if len(reader.pages) > _MAX_PAGES:
            raise StatementError("too_large")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except StatementError:
        raise
    except Exception as exc:  # pypdf raises many things on a damaged file
        raise StatementError("unreadable") from exc
    return parse_inter_us(text)


def parse_inter_us(text: str) -> Statement:
    if "DriveWealth" not in text or "Account Statement" not in text:
        raise StatementError("unknown_format")
    period = _US_PERIOD.search(text)
    summary = _US_SUMMARY.search(text)
    if period is None or summary is None:
        raise StatementError("no_period")
    first, last = (datetime.strptime(day, "%B %d, %Y").date() for day in period.groups())

    gross: dict[tuple[date, str, str], Decimal] = defaultdict(Decimal)
    tax: dict[tuple[date, str, str], Decimal] = defaultdict(Decimal)
    about: dict[tuple[date, str, str], tuple[str, Optional[Decimal]]] = {}
    unread: dict[str, tuple[int, Decimal]] = {}
    for row in _us_rows(text):
        _, settled, currency, activity, description, *_, money = row.groups()
        amount = _us_money(money)
        if not activity.startswith("DIV"):
            if _US_INTEREST.search(activity):
                count, total = unread.get(activity, (0, Decimal("0")))
                unread[activity] = (count + 1, total + amount)
            continue
        symbol, _, rest = description.partition(" - ")
        key = (_us_date(settled), symbol, currency)
        # DIV is the dividend; DIVNRA, and any other DIV…, is tax taken from it.
        if activity == "DIV":
            gross[key] += amount
            share = _US_PER_SHARE.search(rest)
            about[key] = (rest.split(" - DIV:")[0], Decimal(share.group(1)) if share else None)
        else:
            tax[key] -= amount

    payouts = []
    for key in sorted(set(gross) | set(tax)):
        day, symbol, currency = key
        name, per_share = about.get(key, (symbol, None))
        net = gross[key] - tax[key]
        if net == 0:
            continue
        payouts.append(StatementPayout(
            date=day, kind="dividend", code=symbol[:255], name=f"{symbol} - {name}"[:255],
            amount=net, tax=max(tax[key], Decimal("0")), currency=currency,
            unit_amount=per_share, institution="Inter Securities LLC",
        ))

    # The statement's own total proves every row was read; without it a layout
    # change would lose dividends silently.
    read = sum((p.amount for p in payouts), Decimal("0")) + sum(
        (total for _, total in unread.values()), Decimal("0")
    )
    if read != _us_money(summary.group(1)):
        raise StatementError("total_mismatch")
    return Statement(
        source=INTER_US, payouts=payouts, first=first, last=last, unread=unread,
        year_total=_us_money(summary.group(2)),
    )
