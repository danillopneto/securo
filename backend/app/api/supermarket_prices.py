"""Supermarket prices for "Comparar preços", and the shopping list (ADR F0072).
Mounted only with SUPERMARKET_PRICES_ENABLED. Nothing here calls a supermarket."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.module_gate import require_module, require_module_write
from app.core.workspace_context import WorkspaceContext
from app.schemas.supermarket_prices import (
    MarketRead,
    OverviewRead,
    PaidRead,
    PeriodRead,
    PriceRead,
    ProductDetailRead,
    ProductRead,
    SearchRead,
    SimilarRead,
)
from app.services import supermarket_compare_service as comparing
from app.services import supermarket_price_service as prices
from app.services.module_service import ModuleId

router = APIRouter(prefix="/api/supermarket-prices", tags=["supermarket-prices"])

_read = require_module(ModuleId.TRANSACTIONS)
_write = require_module_write(ModuleId.TRANSACTIONS)
_ENDING_SHOWN = 30


def _missing() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"code": "not_found"})


async def _to_read(session: AsyncSession, found: list[prices.FoundProduct]) -> list[ProductRead]:
    links = await comparing.flyer_links(session, [(p.listing, p.row) for item in found for p in item.prices])
    return [
        ProductRead(id=item.product.id, name=item.product.name, prices=[
            PriceRead(
                market=p.listing.supermarket, market_name=p.market, name=p.listing.name, price=p.row.price,
                normal_price=p.row.normal_price, currency=p.row.currency, unit=p.listing.unit,
                per_measure=p.per_measure[0] if p.per_measure else None,
                measure=p.per_measure[1] if p.per_measure else None,
                club=p.row.club, current=p.current, valid_until=p.row.valid_until, last_seen_on=p.row.last_seen_on,
                flyer_url=links.get(p.row.id),
            ) for p in item.prices
        ])
        for item in found
    ]


@router.get("", response_model=OverviewRead)
async def read_overview(
    _ctx: WorkspaceContext = Depends(_read), session: AsyncSession = Depends(get_async_session)
):
    ending = await prices.ending_today(session)
    return OverviewRead(
        markets=[MarketRead(name=row["supermarket"], **{key: row[key] for key in MarketRead.model_fields if key != "name"})
                 for row in await prices.coverage(session)],
        ending_today=await _to_read(session, ending[:_ENDING_SHOWN]), ending_total=len(ending),
    )


@router.get("/search", response_model=SearchRead)
async def search_products(
    q: str = Query(min_length=2, max_length=200), limit: int = Query(default=30, ge=1, le=100),
    _ctx: WorkspaceContext = Depends(_read), session: AsyncSession = Depends(get_async_session),
):
    found, total = await prices.search(session, text=q, limit=limit)
    return SearchRead(products=await _to_read(session, found), total=total)


@router.get("/similar", response_model=list[SimilarRead])
async def find_similar(
    q: str = Query(min_length=2, max_length=400),
    _ctx: WorkspaceContext = Depends(_read), session: AsyncSession = Depends(get_async_session),
):
    found = await comparing.similar(session, q)
    read = await _to_read(session, [item.product for item in found])
    return [SimilarRead(**product.model_dump(), exact=item.exact) for product, item in zip(read, found, strict=True)]


@router.get("/products/{product_id}", response_model=ProductDetailRead)
async def read_product(
    product_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(_read), session: AsyncSession = Depends(get_async_session),
):
    answer = await prices.history(session, product_id)
    if answer is None:
        raise _missing()
    found, periods = answer
    rows = [(p, row) for p in found.prices for row in periods[p.listing.id]]
    links = await comparing.flyer_links(session, [(p.listing, row) for p, row in rows])
    # The older ones are for the chart, unless they are all there is.
    since = prices.recent()
    latest = [price for price in found.prices if price.row.last_seen_on >= since] or found.prices
    [product] = await _to_read(session, [prices.FoundProduct(found.product, latest)])
    return ProductDetailRead(
        **product.model_dump(),
        listed=await comparing.is_listed(session, ctx.id, product_id),
        periods=[
            PeriodRead(
                market=p.listing.supermarket, market_name=p.market, unit=p.listing.unit, price=row.price,
                club=row.club, first_seen_on=row.first_seen_on, last_seen_on=row.last_seen_on,
                flyer_url=links.get(row.id),
            ) for p, row in sorted(rows, key=lambda pair: pair[1].first_seen_on)
        ],
        paid=[PaidRead(**vars(one)) for one in await comparing.paid(session, ctx.id, found)],
    )


@router.get("/list", response_model=list[ProductRead])
async def read_shopping_list(
    ctx: WorkspaceContext = Depends(_read), session: AsyncSession = Depends(get_async_session)
):
    return await _to_read(session, await comparing.read_list(session, ctx.id))


@router.get("/list/suggestions", response_model=list[ProductRead])
async def suggest_for_list(
    ctx: WorkspaceContext = Depends(_read), session: AsyncSession = Depends(get_async_session)
):
    return await _to_read(session, await comparing.suggestions(session, ctx.id))


@router.put("/list/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def add_to_shopping_list(
    product_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(_write), session: AsyncSession = Depends(get_async_session),
):
    if not await comparing.add_to_list(session, ctx.id, product_id):
        raise _missing()


@router.delete("/list/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_from_shopping_list(
    product_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(_write), session: AsyncSession = Depends(get_async_session),
):
    await comparing.remove_from_list(session, ctx.id, product_id)
