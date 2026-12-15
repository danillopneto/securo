# F0007. The instance has its own name and logo

- Status: Accepted
- Date: 2026-12-14
- Origin: this fork (numbered on the fork's own line, like the `fork` migrations, so upstream's ADR numbers never collide with it)

## Context

The person running the instance wants it to carry their own name and logo instead of Securo's: in the sidebar, on the sign-in screens, in the browser tab, on the installed app, in emails and in authenticator apps.

Three scopes were weighed. Per user does not reach the screens shown before sign-in. Per workspace reaches the shell but not the sign-in screens, the tab icon, the installed app or the emails sent to a person, since none of those has a workspace, and one person can be in several. Per instance reaches every place, and is what a self-hosted install needs: one brand, chosen by whoever runs the server.

The name appears in about 55 strings per locale, in 20 locale files. Upstream changes those files in almost every release, so rewriting them would conflict with every merge from upstream, and every string upstream adds would still say Securo.

## Decision

The instance has one name and one logo, the same for every visitor, set by the operator.

- **Settings**: `APP_NAME` (existing, default Securo) and `APP_LOGO_PATH`, an image file on the server. Compose mounts the host folder named branding, next to the Compose file, read-only at `/branding` (`BRANDING_HOST_PATH` to change the host folder). Unset, nothing changes (ADR 0004).
- **Logo file**: decoded and re-encoded as PNG by `invoice_logo_service.normalise`, bounded to 512 pixels and 5 MB. SVG and anything that is not a raster image are refused, so the bytes served are never something a browser can run. An unreadable or unusable file logs a warning and keeps the default; it never stops the instance. The file is read again when its modification time or size changes.
- **Public routes** (`backend/app/api/branding.py`): `GET /api/branding` (name and URLs), `/api/branding/logo`, `/api/branding/icon/{size}` (square icons for the tab, the home screen and installed apps) and `/api/branding/manifest.webmanifest`. No sign-in: the sign-in screens need them, and they carry only what the operator shows every visitor. Image URLs carry a hash of the file (`?v=`), so a replaced logo is a new URL.
- **Frontend**: `frontend/src/lib/branding.ts` holds the brand in a small store, loaded once in `frontend/src/main.tsx`. `ShellLogo` draws the logo when there is one; the sign-in panel and the first-run conversation show the name; the tab title and icons follow it. An i18next post-processor replaces the capitalised word Securo in every translated string with the instance's name, so the locale files stay as upstream has them.
- **Page as served**: link previews and the first paint never see what JavaScript sets. `frontend/docker-entrypoint.d/30-instance-branding.sh` writes the name, the Open Graph tags (the image only with a logo and `FRONTEND_URL`) and `APP_LANGUAGE` into `index.html` when the frontend container starts, escaped, from the build's own copy. The nginx templates stay as upstream has them.
- **First language**: `APP_LANGUAGE`, English when unset, is the language for a browser that has not picked one. It arrives in `<html lang>` (`DEFAULT_LANGUAGE` in `frontend/src/lib/i18n.ts`). A language picked in the browser wins, then the account's. An English cached only as the old fallback is forgotten (`frontend/src/lib/default-language.ts`).
- **Installed app**: `frontend/index.html` links the manifest from the backend, which names the app and lists the logo's icons, or Securo's files in `frontend/public` without a logo.
- **Backend**: the TOTP issuer, the passkey prompt (unless `WEBAUTHN_RP_NAME` is set to something else) and the emails use the name.

## Consequences

- Changing `APP_NAME` or `APP_LOGO_PATH` needs the containers recreated (`docker compose up -d`). Replacing the file needs nothing.
- An installed app keeps the icon it was installed with until it is reinstalled; operating systems cache it.
- The manifest is served under `/api`, which the service worker never caches; an installed app already holds its manifest, so this changes nothing offline.
- Only the image built from `frontend/Dockerfile` rewrites the page. The development server, and a backend serving the frontend itself (`FRONTEND_DIST_PATH`), keep Securo's title in previews and English as the first language.
- Messaging apps cache previews by address, so a link already shared may show the old one for days.
- The replacement is by word, not by meaning: a language whose grammar gives the name an article or gender may read slightly off with another name.
- Codes already enrolled in an authenticator app keep their old label; they keep working.

## Enforced by

- `backend/tests/test_branding.py`: the default is Securo without a logo; the routes need no sign-in; the logo is re-encoded, bounded and served with `nosniff`; icons are square; a replaced file changes the URL; SVG, unreadable, missing and oversized files keep the default; the name is trimmed and bounded; the manifest, the TOTP issuer and the passkey name follow it.
- `frontend/src/lib/branding.test.ts` and `frontend/src/components/shell-logo-branding.test.tsx`: the replacement touches only the capitalised word; the logo replaces the shell; the sign-in panel, translated strings, tab title and icons follow the brand.
- `frontend/src/lib/instance-page.test.ts`, `frontend/src/lib/default-language.test.ts` and `frontend/src/lib/account-language.test.ts`: the served page carries the escaped name, tags and language, and is unchanged with nothing set; a cached fallback gives way to the instance's language, a picked one does not.
