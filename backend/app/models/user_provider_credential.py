import uuid

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class UserProviderCredential(Base):
    """An encrypted provider setting a person sets for themselves (ADR F0003).

    It follows the person into every workspace: their own connections of the
    provider are created and synced under it. No `workspace_id`, like a
    user's own LLM keys: it belongs to the person, not to any workspace.
    """

    __tablename__ = "user_provider_credentials"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
