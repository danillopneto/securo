"""Operators the rule editor offers beyond equality, as the engine reads them."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services.rule_engine import evaluate_conditions


def _tx(**fields):
    base = {"amount": Decimal("26.95"), "type": "debit", "date": date(2026, 3, 1)}
    return SimpleNamespace(**{**base, **fields})


def test_amount_different_from_a_typed_negative_value():
    rule = [{"field": "amount", "op": "not_equals", "value": "-26.95"}]
    assert not evaluate_conditions("and", rule, _tx())
    assert evaluate_conditions("and", rule, _tx(amount=Decimal("30.00")))
    # A credit of 26.95 is +26.95, so it differs from -26.95.
    assert evaluate_conditions("and", rule, _tx(type="credit"))


def test_date_different_from():
    rule = [{"field": "date", "op": "not_equals", "value": "2026-03-01"}]
    assert not evaluate_conditions("and", rule, _tx())
    assert evaluate_conditions("and", rule, _tx(date=date(2026, 3, 2)))
