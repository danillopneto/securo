# F0018. Notifications reach the phone by Web Push

- Status: Accepted
- Date: 2026-12-20
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0041 (notifications, and the place it opened for channels), ADR 0016 (every outbound call is gated; this record adds a row to its list), ADR 0004 (optional means one switch, off by default)

## Context

ADR 0041 raises each notification once and hands it to any channel a person chose, but shipped none: a bill due today or a bank that stopped syncing was only seen by someone who opened the app. The instance this fork runs is used from phones, with the app added to the iPhone's Home Screen. Since iOS 16.4 such an app can receive Web Push, as Android, desktop Chrome, Edge and Firefox do, with no app store, no account with any service and no cost: the browser's own push service carries a message encrypted for the device and signed with a key the instance makes for itself (VAPID).

## Decision

- **Web Push is the first channel**, `web_push`, registered by `notification_channels._register_configured` only with `WEB_PUSH_ENABLED`. Off, nothing of it is imported, its routes are not mounted, and the worker schedules no delivery (ADR 0004).
- **The instance's own key.** `WEB_PUSH_VAPID_PRIVATE_KEY`, made once with `python -m app.services.web_push_key`, and `WEB_PUSH_SUBJECT`, a `mailto:` or `https:` contact the push services ask for. Settings refuse to start with the switch on and either missing.
- **A device belongs to the person** (`push_subscriptions`, no `workspace_id`): it gets what the person chose in each workspace they belong to, through the preferences ADR 0041 already keeps per workspace, kind and channel. As every channel outside the app, `web_push` is off for every kind until the person turns it on. The same device turned on again takes its row over, also from someone else who signed in there before. One person has at most ten devices.
- **Routes about the caller alone**: `GET /api/push/key`, `GET` and `POST /api/push/devices`, `DELETE /api/push/devices/{id}`, `POST /api/push/test` (a push now, limited to 5 a minute). Not workspace data, so they sit in the write-gate allowlist with that reason, and they stay closed to access tokens (ADR 0012).
- **Only the browsers' push services are called.** A device is accepted only with an `https` endpoint on Apple's, Google's, Mozilla's or Microsoft's push hosts (no other port, no credentials in the address), and keys of the right length. The server never posts to an address a client made up (OWASP A10, server-side request forgery).
- **The words are written on the server** (`push_text.py`), as ADR 0041 foresaw for the first channel: the phone shows a push with the app closed. Brazilian Portuguese for any Portuguese, English otherwise; each device reads the language the app had when it was turned on there, else the person's saved one. A kind without words still arrives, as "You have a new notification". Each push carries the page a tap opens, the same one the app's own list opens, and the instance's logo as its icon when one is set (ADR F0007).
- **The phone keeps one copy of the same news**: the tag is the kind and a digest of its facts, so news raised again replaces itself and other news stays.
- **A device the push service no longer knows (404, 410) is forgotten**; with none left the delivery gives up (`no_device`). Any other failure is tried again on ADR 0041's schedule. The service's own words are never kept: they may hold the endpoint.
- **The service worker** gets the handler from `frontend/public/push-sw.js` through Workbox's `importScripts`; nginx and the Helm chart serve it uncached, like `sw.js`, so a deploy reaches the phones.
- **On the Preferences tab** a card turns the device on (asking the browser from a tap, as Safari requires), sends a test and turns it off. On an iPhone or iPad outside the Home Screen app it explains how to add it. Once a device is on, each kind has two switches, App and Phone.

ADR 0016's list gains a row: Web Push services (Apple, Google, Mozilla, Microsoft), from `services/web_push_service.py`, only with `WEB_PUSH_ENABLED`, to the devices people turned on.

## Consequences

- A push reaches the phone a minute or so after the notification is raised: deliveries run every minute (ADR 0041).
- Languages other than Portuguese and English get English pushes, while the app itself speaks them. Adding one is a table in `push_text.py`.
- Deleting the app from an iPhone's Home Screen ends its subscription; the next push finds it gone and forgets the device. A new key does the same to every device.
- A tap opens the page in the workspace the app is on; a notification from another workspace opens there too.

## Enforced by

- `backend/tests/test_web_push.py`: the words in each language and the fallback, accepted and refused endpoints, the routes for the caller alone, a notification asked for on the phone pushed to each device in its language, forgotten devices removed, no device giving up, a passing failure tried again, the key command.
- `backend/tests/test_workspace_boundary_schema.py`, `backend/tests/test_write_permission_coverage.py`, `backend/tests/api_contract/`.
- `frontend/src/lib/web-push.test.ts`, `frontend/src/components/push-device-card.test.tsx`, `.github/ci/test_nginx_conf.py`.
