"""Fork-only reading of a Pix counterparty's name and its Pascal Case.

Kept apart from ``pluggy.py`` on purpose: upstream changes that file often,
and the fork touches it with one call each so merges stay clean.

Some banks (Mercado Pago among them) send a Pix with ``paymentData`` holding
only the counterparty's CPF and the name in the description alone:
"Pix enviado NAME", "Pix enviado  - NAME", "Pix enviado por Whatsapp NAME",
"Pagamento de Pix QR Code NAME", "Pix recebido NAME". Without reading it the
payee is named after the bare document.
"""

import re
from typing import Optional

#: The lead of each statement line, by the direction whose counterparty it
#: names. The longer lead is listed first so "por Whatsapp" is not read as
#: part of the name.
_PIX_DESCRIPTION_LEADS = {
    "debit": (
        re.compile(r"^\s*pix\s+enviado\s+por\s+whatsapp\s+(?:-\s*)?(?P<name>.+?)\s*$", re.I),
        re.compile(r"^\s*pagamento\s+de\s+pix\s+qr\s+code\s+(?:-\s*)?(?P<name>.+?)\s*$", re.I),
        re.compile(r"^\s*pix\s+enviado\s+(?:-\s*)?(?P<name>.+?)\s*$", re.I),
    ),
    "credit": (
        re.compile(r"^\s*pix\s+recebido\s+(?:-\s*)?(?P<name>.+?)\s*$", re.I),
    ),
}


def pix_description_payee(description: object, txn_type: str) -> Optional[str]:
    """The counterparty a Pix statement line names after its lead, if any.

    A name with a digit is not taken: it is a code or a document, and other
    readers in ``pluggy.py`` already handle those layouts.
    """
    if not isinstance(description, str):
        return None
    for pattern in _PIX_DESCRIPTION_LEADS.get(txn_type, ()):
        match = pattern.match(description)
        if match is None:
            continue
        name = " ".join(match.group("name").split())
        if not name or any(c.isdigit() for c in name) or not any(c.isalpha() for c in name):
            return None
        return name
    return None


#: A run of letters: each one starts with a capital ("D'ÁVILA" -> "D'Ávila").
_LETTERS = re.compile(r"[^\W\d_]+")


def pascal_case_name(name: str) -> str:
    """A person's name with every word capitalized: "JOSÉ DA SILVA" -> "José Da Silva".

    The same rule as PostgreSQL's ``initcap``, which renamed the payees
    already stored, so a resync does not tell the two spellings apart.
    """
    return _LETTERS.sub(lambda match: match.group().capitalize(), " ".join(name.split()))
