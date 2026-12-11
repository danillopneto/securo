"""A person's own provider account, used for their connections in every workspace (ADR F0003).

About the caller alone: no workspace is entered, and nothing here can read or
change anyone else's values. Values are write-only: they are encrypted when
saved and never answered back, not even masked.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import current_active_user
from app.core.config import get_settings
from app.core.database import get_async_session
from app.models.user import User
from app.services import provider_settings

router = APIRouter(prefix="/api/users/me/provider-credentials", tags=["provider-credentials"])


class UserProviderCredentialRead(BaseModel):
    """Credential values and ciphertext are intentionally excluded."""

    name: str
    fields: list[str]
    has_credentials: bool
    #: A saved value that can no longer be decrypted.
    invalid: bool
    #: The person's own connections of the provider, in every workspace.
    connections: int
    can_store_secrets: bool


def _refuse_on_managed_instance() -> None:
    # The operator sets the providers up on a managed instance (ADR 0045).
    if get_settings().managed_instance:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "instance_managed",
                "message": "Provider credentials are configured by the operator on this instance",
            },
        )


@router.get("", response_model=list[UserProviderCredentialRead])
async def list_my_provider_credentials(
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    return await provider_settings.user_provider_status(session, user.id)


@router.put("/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def set_my_provider_credentials(
    provider: str,
    request: Request,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    _refuse_on_managed_instance()
    # Parse explicitly so schema validation errors cannot echo submitted secrets.
    try:
        body = await request.json()
        if not isinstance(body, dict) or set(body) != {"values"} or not isinstance(body["values"], dict):
            raise ValueError("Invalid provider settings")
        await provider_settings.set_user_credentials(session, provider, user.id, body["values"])
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except provider_settings.ProviderAccountChangeError:
        raise HTTPException(status_code=409, detail="provider_account_change") from None
    except provider_settings.ProviderCredentialsRejected:
        # Checked with the provider before saving (ADR F0003); nothing was stored.
        raise HTTPException(status_code=400, detail="provider_credentials_rejected") from None
    except provider_settings.ProviderUnreachable:
        raise HTTPException(status_code=502, detail="provider_unreachable") from None
    except provider_settings.SecretStorageUnavailable as exc:
        # Fixed server-side text, never the submitted values.
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid provider settings") from None


@router.delete("/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_my_provider_credentials(
    provider: str,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    _refuse_on_managed_instance()
    try:
        await provider_settings.remove_user_credentials(session, provider, user.id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except provider_settings.ProviderAccountChangeError:
        raise HTTPException(status_code=409, detail="provider_account_change") from None
