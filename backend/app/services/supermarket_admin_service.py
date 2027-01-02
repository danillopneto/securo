"""What the admin's page about supermarket prices shows (ADR F0072)."""
from __future__ import annotations

import uuid
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import today_in
from app.models.supermarket_price import SupermarketCollection, SupermarketFlyer, SupermarketFlyerItem
from app.providers.supermarkets import SUPERMARKETS, Supermarket, collected
from app.schemas.supermarket_admin import (
    Answered,
    ConnectionChoice,
    FlyerQuestion,
    MarketState,
    PairQuestion,
    ProductSide,
    SuggesterState,
    SupermarketAdminRead,
)
from app.services import supermarket_flyer_service as flyers
from app.services import supermarket_match_service as match
from app.services import supermarket_settings_service as settings
from app.services.document_ai_settings_service import document_ai_available

_LATEST = 30


def _name(key: str) -> str:
    return SUPERMARKETS[key].name if key in SUPERMARKETS else key


def _side(side: match.Side) -> ProductSide:
    return ProductSide(name=side.name, supermarkets=[_name(key) for key in side.supermarkets])


async def read(session: AsyncSession, user_id: uuid.UUID) -> SupermarketAdminRead:
    chosen = await settings.choices(session)
    readable = {market.key for market in collected()}
    return SupermarketAdminRead(
        collect=chosen.collect,
        markets=[
            await _market(session, market, market.key not in chosen.off, market.key in readable)
            for market in SUPERMARKETS.values()
        ],
        suggester=await _suggester(session, chosen, user_id),
        pairs=[
            PairQuestion.model_validate({
                "id": question.pair.id, "one": _side(question.one), "other": _side(question.other),
                "suggestion": question.pair.suggestion,
            })
            for question in await match.waiting(session)
        ],
        offers=[
            FlyerQuestion.model_validate({
                "id": item.id, "supermarket": market.name, "name": item.name, "price": item.price,
                "other_price": item.other_price, "currency": market.currency, "unit": item.unit,
                "valid_until": end, "flyer_url": flyer.url,
            })
            for market in SUPERMARKETS.values()
            for item, flyer, end in await flyers.doubts(session, market, today_in(market.timezone))
        ],
        answered=await _answered(session),
    )


async def _market(session: AsyncSession, market: Supermarket, on: bool, can_read: bool) -> MarketState:
    state = MarketState(key=market.key, name=market.name, city=market.city, on=on, can_read=can_read)
    last = await session.scalar(
        select(SupermarketCollection).where(SupermarketCollection.supermarket == market.key)
        .order_by(SupermarketCollection.day.desc()).limit(1)
    )
    today = today_in(market.timezone)
    if last is not None:
        state = state.model_copy(update={
            "day": last.day, "today": last.day == today, "status": last.status, "error_code": last.error_code,
            "finished_at": last.finished_at, "offers": last.offers,
        })
    if market.flyers is not None:
        day = await flyers.last_listed(session, market.key)
        rows = await session.execute(
            select(SupermarketFlyer.status, func.count())
            .where(SupermarketFlyer.supermarket == market.key, SupermarketFlyer.listed_on == day)
            .group_by(SupermarketFlyer.status)
        )
        counts = Counter({status: count for status, count in rows})
        state = state.model_copy(update={
            "flyers_read": counts["read"], "flyers_waiting": counts["pending"], "flyers_failed": counts["failed"],
        })
    return state


async def _suggester(session: AsyncSession, chosen: settings.Choices, user_id: uuid.UUID) -> SuggesterState:
    if not document_ai_available():
        return SuggesterState(available=False)
    own = await settings.connections(session, user_id)
    # One deleted, or whose owner is no longer an admin, suggests nothing: shown as none.
    active = await settings.suggester(session)
    others = active.configured and all(row.id != active.connection_id for row in own)
    return SuggesterState(
        available=True, connection_id=active.connection_id, others_name=active.connection_name if others else None,
        error_code=await settings.ai_error(session) if active.configured else None,
        choices=[ConnectionChoice(id=row.id, name=row.name, model=row.default_model or "") for row in own],
    )


async def _answered(session: AsyncSession) -> list[Answered]:
    latest = [
        Answered.model_validate({
            "id": question.pair.id, "kind": "pair", "answer": question.pair.answer,
            "by_rule": question.pair.answered_by == "rule", "answered_at": question.pair.answered_at,
            "one": question.one.name, "other": question.other.name,
        })
        for question in await match.answered(session, _LATEST)
    ]
    rows = await session.execute(
        select(SupermarketFlyerItem, SupermarketFlyer)
        .join(SupermarketFlyer, SupermarketFlyer.id == SupermarketFlyerItem.flyer_id)
        .where(SupermarketFlyerItem.answer.is_not(None))
        .order_by(SupermarketFlyerItem.answered_at.desc(), SupermarketFlyerItem.id).limit(_LATEST)
    )
    for item, flyer in rows:
        name, price, _ = flyers.said(item)
        market = SUPERMARKETS.get(flyer.supermarket)
        latest.append(Answered(
            id=item.id, kind="offer", answer=item.answer, answered_at=item.answered_at, one=name,
            other=_name(flyer.supermarket), price=price, currency=market.currency if market else "BRL",
        ))
    return sorted(latest, key=lambda entry: entry.answered_at, reverse=True)[:_LATEST]
