"""An account's uploaded logo: upload, read, replace, remove, and the files behind them."""
import io
import uuid
from decimal import Decimal

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.providers import get_storage_provider
from app.services import account_closing_service, account_logo_service, backup_service


def _image(size: tuple[int, int] = (8, 8), fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (79, 70, 229)).save(buf, format=fmt)
    return buf.getvalue()


async def _upload(client: AsyncClient, headers, account_id, data: bytes, content_type="image/png"):
    return await client.post(
        f"/api/accounts/{account_id}/logo",
        headers=headers,
        files={"file": ("logo", data, content_type)},
    )


async def _file_exists(key: str) -> bool:
    try:
        await get_storage_provider().download(key)
    except FileNotFoundError:
        return False
    return True


async def _manual_account(client: AsyncClient, headers) -> str:
    resp = await client.post(
        "/api/accounts",
        headers=headers,
        json={"name": "Wallet", "type": "wallet", "balance": 0, "currency": "BRL"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


@pytest.mark.asyncio
async def test_upload_sets_logo_and_serves_it_as_png(client: AsyncClient, auth_headers, test_account):
    resp = await _upload(client, auth_headers, test_account.id, _image(fmt="JPEG"), "image/jpeg")
    assert resp.status_code == 200, resp.text
    logo_id = resp.json()["logo_id"]
    assert logo_id

    listed = (await client.get("/api/accounts", headers=auth_headers)).json()
    assert next(a for a in listed if a["id"] == str(test_account.id))["logo_id"] == logo_id

    served = await client.get(f"/api/accounts/{test_account.id}/logo", headers=auth_headers)
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(served.content)).format == "PNG"


@pytest.mark.asyncio
async def test_custom_logo_does_not_replace_the_institution_logo_field(
    client: AsyncClient, auth_headers, test_account
):
    """Both travel: the client shows logo_id first and falls back to the institution's."""
    before = (await client.get(f"/api/accounts/{test_account.id}", headers=auth_headers)).json()
    after = (await _upload(client, auth_headers, test_account.id, _image())).json()
    assert after["institution_logo_url"] == before["institution_logo_url"]


@pytest.mark.asyncio
async def test_large_image_is_scaled_down(client: AsyncClient, auth_headers, test_account):
    await _upload(client, auth_headers, test_account.id, _image((1200, 600)))
    served = await client.get(f"/api/accounts/{test_account.id}/logo", headers=auth_headers)
    width, height = Image.open(io.BytesIO(served.content)).size
    assert max(width, height) == account_logo_service.MAX_EDGE
    assert (width, height) == (160, 80)


@pytest.mark.asyncio
async def test_replacing_a_logo_removes_the_old_file(
    client: AsyncClient, auth_headers, test_account, test_workspace: Workspace
):
    first = (await _upload(client, auth_headers, test_account.id, _image())).json()["logo_id"]
    second = (await _upload(client, auth_headers, test_account.id, _image())).json()["logo_id"]

    assert second != first
    assert not await _file_exists(account_logo_service.storage_key(test_workspace.id, uuid.UUID(first)))
    assert await _file_exists(account_logo_service.storage_key(test_workspace.id, uuid.UUID(second)))


@pytest.mark.asyncio
async def test_remove_clears_logo_and_file(
    client: AsyncClient, auth_headers, test_account, test_workspace: Workspace
):
    logo_id = (await _upload(client, auth_headers, test_account.id, _image())).json()["logo_id"]

    resp = await client.delete(f"/api/accounts/{test_account.id}/logo", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["logo_id"] is None
    assert not await _file_exists(account_logo_service.storage_key(test_workspace.id, uuid.UUID(logo_id)))
    served = await client.get(f"/api/accounts/{test_account.id}/logo", headers=auth_headers)
    assert served.status_code == 404


@pytest.mark.asyncio
async def test_remove_without_a_logo_is_a_no_op(client: AsyncClient, auth_headers, test_account):
    resp = await client.delete(f"/api/accounts/{test_account.id}/logo", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["logo_id"] is None


@pytest.mark.asyncio
async def test_logo_survives_a_patch_of_other_fields(client: AsyncClient, auth_headers, test_account):
    """logo_id is read-only on PATCH: editing the account must not drop or set it."""
    logo_id = (await _upload(client, auth_headers, test_account.id, _image())).json()["logo_id"]
    resp = await client.patch(
        f"/api/accounts/{test_account.id}",
        headers=auth_headers,
        json={"display_name": "Everyday", "logo_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["logo_id"] == logo_id


@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        (b"not an image at all", "image/png"),
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/svg+xml"),
        (b"%PDF-1.4", "application/pdf"),
    ],
)
@pytest.mark.asyncio
async def test_rejects_what_is_not_a_usable_image(
    client: AsyncClient, auth_headers, test_account, data, content_type
):
    resp = await _upload(client, auth_headers, test_account.id, data, content_type)
    assert resp.status_code == 400
    account = (await client.get(f"/api/accounts/{test_account.id}", headers=auth_headers)).json()
    assert account["logo_id"] is None


@pytest.mark.asyncio
async def test_rejects_a_file_over_the_size_limit(client: AsyncClient, auth_headers, test_account):
    oversized = b"\x89PNG" + b"\0" * account_logo_service.MAX_UPLOAD_BYTES
    resp = await _upload(client, auth_headers, test_account.id, oversized)
    assert resp.status_code == 400
    assert "too large" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_viewer_can_read_but_not_change(
    client: AsyncClient, auth_headers, viewer_auth_headers, test_account
):
    await _upload(client, auth_headers, test_account.id, _image())

    assert (await _upload(client, viewer_auth_headers, test_account.id, _image())).status_code == 403
    deleted = await client.delete(f"/api/accounts/{test_account.id}/logo", headers=viewer_auth_headers)
    assert deleted.status_code == 403
    served = await client.get(f"/api/accounts/{test_account.id}/logo", headers=viewer_auth_headers)
    assert served.status_code == 200


@pytest.mark.asyncio
async def test_unknown_account_is_404(client: AsyncClient, auth_headers):
    missing = uuid.uuid4()
    assert (await _upload(client, auth_headers, missing, _image())).status_code == 404
    assert (await client.get(f"/api/accounts/{missing}/logo", headers=auth_headers)).status_code == 404
    assert (await client.delete(f"/api/accounts/{missing}/logo", headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_another_workspaces_account_is_out_of_reach(
    client: AsyncClient, auth_headers, session: AsyncSession, test_user: User
):
    other = Workspace(
        id=uuid.uuid4(), name="Other", kind="personal",
        created_by_user_id=test_user.id, default_currency="BRL",
    )
    session.add(other)
    await session.flush()
    session.add(WorkspaceMember(id=uuid.uuid4(), workspace_id=other.id, user_id=test_user.id, role="owner"))
    theirs = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=other.id, name="Theirs",
        type="checking", balance=Decimal("0"), currency="BRL", logo_id=uuid.uuid4(),
    )
    session.add(theirs)
    await session.commit()

    assert (await _upload(client, auth_headers, theirs.id, _image())).status_code == 404
    assert (await client.get(f"/api/accounts/{theirs.id}/logo", headers=auth_headers)).status_code == 404
    assert (await client.delete(f"/api/accounts/{theirs.id}/logo", headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_deleting_the_account_removes_its_logo(
    client: AsyncClient, auth_headers, test_workspace: Workspace
):
    account_id = await _manual_account(client, auth_headers)
    logo_id = (await _upload(client, auth_headers, account_id, _image())).json()["logo_id"]

    assert (await client.delete(f"/api/accounts/{account_id}", headers=auth_headers)).status_code == 204
    assert not await _file_exists(account_logo_service.storage_key(test_workspace.id, uuid.UUID(logo_id)))


@pytest.mark.asyncio
async def test_closing_an_account_on_the_instance_lists_its_logo_file(
    client: AsyncClient, auth_headers, session: AsyncSession, test_account, test_workspace: Workspace
):
    logo_id = (await _upload(client, auth_headers, test_account.id, _image())).json()["logo_id"]
    keys = await account_closing_service.stored_files(session, [test_workspace.id])
    assert account_logo_service.storage_key(test_workspace.id, uuid.UUID(logo_id)) in keys


@pytest.mark.asyncio
async def test_backup_round_trip_restores_the_logo(
    client: AsyncClient, auth_headers, session: AsyncSession, test_account, test_workspace: Workspace
):
    logo_id = (await _upload(client, auth_headers, test_account.id, _image())).json()["logo_id"]
    original = (await client.get(f"/api/accounts/{test_account.id}/logo", headers=auth_headers)).content
    # The upload went through the API's session; this one still holds the
    # account as the fixture left it.
    await session.refresh(test_account)

    archive = await backup_service.build_backup_zip(
        session, test_workspace, content=backup_service.BackupContent.data
    )
    restored = await client.post(
        "/api/backups/restore-upload",
        files={"file": ("backup.zip", archive, "application/zip")},
        data={"content": "data", "mode": "new_workspace"},
        headers=auth_headers,
    )
    assert restored.status_code == 200, restored.text
    new_workspace_id = uuid.UUID(restored.json()["workspace_id"])

    stored = await get_storage_provider().download(
        account_logo_service.storage_key(new_workspace_id, uuid.UUID(logo_id))
    )
    assert stored == original
