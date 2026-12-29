"""What a push says, written on the server (ADR F0018).

Inside the app the client writes each sentence from the notification's facts
(`frontend/src/lib/notification-text.ts`). A push is shown by the phone with
no app running, so its words are written here, in the person's language when
there is a text for it (Brazilian Portuguese and English), in English
otherwise. The wording follows the app's own; a kind newer than this table is
said without its words, so it still reaches the phone.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

_MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

_TEXTS: dict[str, dict[str, str]] = {
    "en": {
        "generic": "You have a new notification",
        "open": "Open the app to see it.",
        "connection.title": "{name} stopped syncing",
        "connection.detail": "Open the account to reconnect it.",
        "connection.rateLimited": "The bank keeps reaching its daily limit.",
        "recurring.title": "{name} was not generated",
        "recurring.detail": "It was due on {date}. Check its account and settings.",
        "budget.close": "{name}: {percent}% of the budget used",
        "budget.reached": "{name}: budget used up",
        "budget.detail": "{actual} of {budget}",
        "flag.title": "Overdue reminders: {number}",
        "flag.detail": "Flagged transactions past their reminder date.",
        "match.title": "Matches to review: {number}",
        "match.detail": "{app} found possible matches and needs your answer.",
        "categorySuggestion.title": "Categories to review: {number}",
        "categorySuggestion.detail": "The agent suggested categories for transactions no rule matched.",
        "invoice.title": "{name}: invoice overdue",
        "invoice.detail": "{amount}, due on {date}.",
        "bill.pay": "Due today: {name}",
        "bill.receive": "To receive today: {name}",
        "bill.detail": "{amount}. Mark it paid once it is settled.",
        "lowBalance.title": "Balance too low: {name}",
        "lowBalance.detail": "{missing} short for {bills}, by {date}. Balance: {balance}.",
        "group.added": "{actor} added {name}",
        "group.changed": "{actor} changed {name}",
        "group.batch": "{actor} added shared expenses: {number}",
        "group.share": "Your share in {group}: {amount}",
        "group.paid": "{actor} recorded a payment",
        "backup.title": "Scheduled backup failed",
        "backup.detail": "The last attempt was on {date}. {app} will try again.",
        "quota.title": "Your account is above its limits",
        "quota.detail": "Open the app to see what to remove.",
        "closing.title": "Your account closes on {date}",
        "closing.detail": "Until then you can read and export everything, but nothing can be changed.",
        "routine.detail": "Routine: {name}",
        "detected.title_one": "We found patterns in your transactions and created 1 recurring item.",
        "detected.title_other": "We found patterns in your transactions and created {count} recurring items.",
        "detected.detail": "If any of them isn't really recurring, you can delete it.",
        "receipt.linked_one": "Receipt attached: {name}",
        "receipt.linked_other": "Receipts attached to their transactions: {count}",
        "receipt.linkedDetail": "Open Receipts to check, or to undo it.",
        "receipt.review": "Receipts that need you: {number}",
        "receipt.reviewDetail": "Choose the transaction each one belongs to.",
        "test.title": "Notifications are on",
        "test.detail": "This device will get the notifications you choose.",
    },
    "pt-BR": {
        "generic": "Você tem uma nova notificação",
        "open": "Abra o app para ver.",
        "connection.title": "{name} parou de sincronizar",
        "connection.detail": "Abra a conta para reconectar.",
        "connection.rateLimited": "O banco continua atingindo o limite diário.",
        "recurring.title": "{name} não foi gerada",
        "recurring.detail": "Vencia em {date}. Confira a conta e as configurações.",
        "budget.close": "{name}: {percent}% do orçamento usado",
        "budget.reached": "{name}: orçamento esgotado",
        "budget.detail": "{actual} de {budget}",
        "flag.title": "Lembretes vencidos: {number}",
        "flag.detail": "Transações marcadas cujo lembrete já passou.",
        "match.title": "Correspondências para revisar: {number}",
        "match.detail": "O {app} encontrou possíveis correspondências e precisa da sua resposta.",
        "categorySuggestion.title": "Categorias para revisar: {number}",
        "categorySuggestion.detail": "O agente sugeriu categorias para transações que nenhuma regra pegou.",
        "invoice.title": "{name}: cobrança vencida",
        "invoice.detail": "{amount}, venceu em {date}.",
        "bill.pay": "Vence hoje: {name}",
        "bill.receive": "A receber hoje: {name}",
        "bill.detail": "{amount}. Marque como paga quando acertar.",
        "lowBalance.title": "Saldo insuficiente: {name}",
        "lowBalance.detail": "Faltam {missing} para {bills}, até {date}. Saldo: {balance}.",
        "group.added": "{actor} adicionou {name}",
        "group.changed": "{actor} alterou {name}",
        "group.batch": "{actor} adicionou despesas compartilhadas: {number}",
        "group.share": "Sua parte em {group}: {amount}",
        "group.paid": "{actor} registrou um pagamento",
        "backup.title": "O backup agendado falhou",
        "backup.detail": "A última tentativa foi em {date}. O {app} vai tentar de novo.",
        "quota.title": "Sua conta está acima dos limites",
        "quota.detail": "Abra o app para ver o que remover.",
        "closing.title": "Sua conta será encerrada em {date}",
        "closing.detail": "Até lá, você pode ler e exportar tudo, mas nada pode ser alterado.",
        "routine.detail": "Rotina: {name}",
        "detected.title_one": "Encontramos padrões nas suas transações e criamos 1 recorrência.",
        "detected.title_other": "Encontramos padrões nas suas transações e criamos {count} recorrências.",
        "detected.detail": "Se alguma delas não for recorrente de verdade, é só excluir.",
        "receipt.linked_one": "Comprovante anexado: {name}",
        "receipt.linked_other": "Comprovantes anexados às transações: {count}",
        "receipt.linkedDetail": "Abra Comprovantes para conferir ou desfazer.",
        "receipt.review": "Comprovantes que precisam de você: {number}",
        "receipt.reviewDetail": "Escolha a transação de cada um.",
        "test.title": "Notificações ativadas",
        "test.detail": "Este aparelho vai receber as notificações que você escolher.",
    },
}


@dataclass(frozen=True)
class PushText:
    title: str
    body: str
    url: str


def language(locale: Optional[str]) -> str:
    """The table a locale reads: any Portuguese reads Brazilian Portuguese."""
    if locale and locale.lower().startswith("pt"):
        return "pt-BR"
    return "en"


def _date(value: Any, lang: str) -> str:
    text = str(value or "")
    try:
        day = datetime.fromisoformat(text.replace("Z", "+00:00")).date() if "T" in text else date.fromisoformat(text)
    except ValueError:
        return text
    if lang == "pt-BR":
        return day.strftime("%d/%m/%Y")
    return f"{_MONTHS_EN[day.month - 1]} {day.day}, {day.year}"


def _money(amount: Any, currency: Any, lang: str) -> str:
    try:
        value = Decimal(str(amount))
    except (InvalidOperation, ValueError):
        return f"{currency} {amount}"
    code = str(currency or "").upper()
    grouped = f"{abs(value):,.2f}"
    sign = "-" if value < 0 else ""
    if lang == "pt-BR":
        grouped = grouped.replace(",", "_").replace(".", ",").replace("_", ".")
        symbol = "R$" if code == "BRL" else code
        return f"{sign}{symbol} {grouped}"
    symbol = {"USD": "$", "EUR": "€", "GBP": "£", "BRL": "R$"}.get(code)
    return f"{sign}{symbol}{grouped}" if symbol else f"{sign}{code} {grouped}"


def render(kind: str, data: dict[str, Any], locale: Optional[str], app_name: str) -> PushText:
    """The title, the line under it and the page a tap opens."""
    lang = language(locale)
    words = _TEXTS[lang]

    def t(key: str, **values: Any) -> str:
        return words[key].format(app=app_name, **values)

    d = data or {}
    try:
        if kind == "connection_error":
            detail = t("connection.rateLimited") if d.get("code") == "rate_limited" else t("connection.detail")
            url = f"/plugins/{d['plugin_id']}" if d.get("plugin_id") else "/accounts"
            return PushText(t("connection.title", name=d["name"]), detail, url)
        if kind == "recurring_failed":
            return PushText(
                t("recurring.title", name=d["name"]),
                t("recurring.detail", date=_date(d["date"], lang)),
                "/recurring",
            )
        if kind == "budget_threshold":
            currency = d.get("currency")
            budget = Decimal(str(d["budget"]))
            actual = Decimal(str(d["actual"]))
            percent = int(actual / budget * 100) if budget else 0
            title = (
                t("budget.reached", name=d["name"])
                if int(d.get("threshold", 0)) >= 100
                else t("budget.close", name=d["name"], percent=percent)
            )
            detail = t(
                "budget.detail",
                actual=_money(d["actual"], currency, lang),
                budget=_money(d["budget"], currency, lang),
            )
            return PushText(title, detail, "/budgets")
        if kind == "flag_overdue":
            return PushText(
                t("flag.title", number=d["count"]), t("flag.detail"), "/transactions?flagged=overdue"
            )
        if kind == "reconciliation_pending":
            return PushText(t("match.title", number=d["count"]), t("match.detail"), "/rules?tab=queue")
        if kind == "category_suggestions":
            return PushText(
                t("categorySuggestion.title", number=d["count"]),
                t("categorySuggestion.detail"),
                "/rules?tab=queue",
            )
        if kind == "invoice_overdue":
            return PushText(
                t("invoice.title", name=d["name"]),
                t(
                    "invoice.detail",
                    amount=_money(d["amount"], d.get("currency"), lang),
                    date=_date(d["date"], lang),
                ),
                f"/invoices/{d['invoice_id']}",
            )
        if kind == "bill_due":
            return PushText(
                t("bill.receive" if d["direction"] == "receive" else "bill.pay", name=d["name"]),
                t("bill.detail", amount=_money(d["amount"], d.get("currency"), lang)),
                "/bills",
            )
        if kind == "low_balance":
            bills = ", ".join(str(name) for name in d["bills"])
            if d.get("more"):
                bills += f" (+{int(d['more'])})"
            detail = t(
                "lowBalance.detail",
                missing=_money(d["missing"], d.get("currency"), lang),
                balance=_money(d["balance"], d.get("currency"), lang),
                bills=bills,
                date=_date(d["date"], lang),
            )
            return PushText(t("lowBalance.title", name=d["name"]), detail, f"/accounts/{d['account_id']}")
        if kind == "group_expense":
            url = f"/groups/{d['group_id']}"
            if "count" in d:
                return PushText(t("group.batch", actor=d["actor"], number=d["count"]), str(d["group"]), url)
            title = t("group.changed" if d.get("changed") else "group.added", actor=d["actor"], name=d["name"])
            detail = t("group.share", group=d["group"], amount=_money(d["share"], d.get("currency"), lang))
            return PushText(title, detail, url)
        if kind == "group_settlement":
            detail = (
                f"{d['payer']} → {d['receiver']}: "
                f"{_money(d['amount'], d.get('currency'), lang)} · {d['group']}"
            )
            return PushText(t("group.paid", actor=d["actor"]), detail, f"/groups/{d['group_id']}")
        if kind == "backup_failed":
            return PushText(t("backup.title"), t("backup.detail", date=_date(d["failed_at"], lang)), "/backups")
        if kind == "quota_excess":
            return PushText(t("quota.title"), t("quota.detail"), "/notifications")
        if kind == "account_closing":
            return PushText(t("closing.title", date=_date(d["closing_on"], lang)), t("closing.detail"), "/backups")
        if kind == "agent_routine":
            # The title is the agent's own words, in the person's language (ADR 0070).
            return PushText(
                str(d["title"]),
                t("routine.detail", name=d["routine"]),
                f"/agents/{d['agent_id']}?tab=routines&run={d['run_id']}",
            )
        if kind == "recurring_detected":
            count = int(d["count"])
            title = t("detected.title_one") if count == 1 else t("detected.title_other", count=count)
            return PushText(title, t("detected.detail"), "/recurring?source=detected")
        if kind == "receipt_linked":
            count = int(d["count"])
            one = count == 1 and d.get("name")
            title = t("receipt.linked_one", name=d["name"]) if one else t("receipt.linked_other", count=count)
            return PushText(title, t("receipt.linkedDetail"), "/receipts?tab=linked")
        if kind == "receipt_review":
            return PushText(t("receipt.review", number=d["count"]), t("receipt.reviewDetail"), "/receipts")
        if kind == "push_test":
            return PushText(t("test.title"), t("test.detail"), "/notifications")
    except (KeyError, TypeError, ValueError, InvalidOperation):
        # Facts missing or odd: still say something, as the app does.
        pass
    return PushText(t("generic"), t("open"), "/notifications")
