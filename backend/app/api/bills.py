"""Bills to pay and to receive (ADR F0019), part of the recurring module.

The month's bills come from the recurring definitions and from one-off bills.
Marking one paid, or sharing a transaction among several, records payments
here only: no transaction is created or changed.
"""

import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.module_gate import require_module
from app.core.workspace_context import WorkspaceContext, current_workspace, current_writable_workspace
from app.schemas.bills import (
    BillCandidate,
    BillDetailWrite,
    BillDirection,
    BillPaymentRead,
    BillPaymentWrite,
    BillSkipWrite,
    BillsRead,
    BillWrite,
    CategoryReceivableRead,
    CategoryReceivableWrite,
)
from app.services import bill_service, category_receivable_service
from app.services.module_service import ModuleId

router = APIRouter(
    prefix="/api/bills",
    tags=["bills"],
    dependencies=[Depends(require_module(ModuleId.RECURRING))],
)


@router.get("", response_model=BillsRead)
async def list_bills(
    month: Optional[date] = Query(None, description="Any day of the month; defaults to this month"),
    mine: bool = Query(False, description="Only the bills the caller looks after"),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> BillsRead:
    return await bill_service.list_bills(session, ctx, month, mine)


@router.get("/category-receivables", response_model=list[CategoryReceivableRead])
async def list_category_receivables(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> list[CategoryReceivableRead]:
    """The categories whose spending a payee owes back each month (ADR F0030)."""
    return await category_receivable_service.list_settings(session, ctx)


@router.put("/category-receivables/{category_id}", response_model=CategoryReceivableRead)
async def set_category_receivable(
    category_id: uuid.UUID,
    data: CategoryReceivableWrite,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> CategoryReceivableRead:
    """Set, change or turn off what a category's payee owes back."""
    return await category_receivable_service.set_setting(session, ctx, category_id, data)


@router.get("/candidates", response_model=list[BillCandidate])
async def list_candidates(
    direction: BillDirection,
    around: date,
    q: Optional[str] = Query(None, max_length=100),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> list[BillCandidate]:
    """Transactions that could pay a bill due on `around`."""
    return await bill_service.candidates(session, ctx, direction, around, q)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_bill(
    data: BillWrite,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    bill = await bill_service.create_bill(session, ctx, data)
    return {"id": str(bill.id)}


@router.put("/{bill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def update_bill(
    bill_id: uuid.UUID,
    data: BillWrite,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> Response:
    await bill_service.update_bill(session, ctx, bill_id, data)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{bill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_bill(
    bill_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> Response:
    await bill_service.delete_bill(session, ctx, bill_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/recurring/{recurring_id}", status_code=status.HTTP_204_NO_CONTENT)
async def set_recurring_detail(
    recurring_id: uuid.UUID,
    data: BillDetailWrite,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> Response:
    """Who looks after a recurring definition's bills, who the other side is, and its installments."""
    await bill_service.set_detail(session, ctx, recurring_id, data)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/skips", status_code=status.HTTP_204_NO_CONTENT)
async def skip_occurrence(
    data: BillSkipWrite,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> Response:
    await bill_service.skip(session, ctx, data)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/skips/{recurring_id}/{due_date}", status_code=status.HTTP_204_NO_CONTENT)
async def unskip_occurrence(
    recurring_id: uuid.UUID,
    due_date: date,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> Response:
    await bill_service.unskip(session, ctx, recurring_id, due_date)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/payments", response_model=list[BillPaymentRead], status_code=status.HTTP_201_CREATED)
async def pay_bills(
    data: BillPaymentWrite,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> list[BillPaymentRead]:
    return await bill_service.pay(session, ctx, data)


@router.delete("/payments/{payment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_payment(
    payment_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> Response:
    await bill_service.remove_payment(session, ctx, payment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
