import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PushSubscription(Base):
    """One device a person turned Web Push on for (ADR F0018).

    It belongs to the person, not to a workspace: a phone gets what the
    person chose in each workspace they belong to. The endpoint is the
    browser's push service address for that device, unique, so turning it on
    again on the same device (or after someone else signed in there) takes the
    row over instead of adding a second one.
    """

    __tablename__ = "push_subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    endpoint: Mapped[str] = mapped_column(String(1000), unique=True)
    p256dh: Mapped[str] = mapped_column(String(255))
    auth: Mapped[str] = mapped_column(String(255))
    # What the browser said it was, to tell devices apart in the list.
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # The app's language on the device when it was turned on: what a push says.
    locale: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
