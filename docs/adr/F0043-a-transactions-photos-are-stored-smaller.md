# F0043. A transaction's photos are stored smaller than they were sent

- Status: Accepted
- Date: 2026-12-26
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0019 (storage), ADR F0035 (the items of a purchase), ADR F0039 (receipts wait for their transaction)

## Context

A phone's photo of a receipt is 2 to 3.3 MB and was stored as sent. The model never saw it at that size: it reads a copy of at most 2000 pixels. Every backup carries every photo again, so the backups grow by all the photos, every day.

## Decision

- **Photos are made smaller when they are received**, on the server, whichever screen or client sends them: a transaction's attachments (also the ones added for a purchase's items) and the receipts queue. `backend/app/services/photo_shrink.py` does it.
- **At most 1500 pixels on the shorter side, as JPEG at quality 82.** A 3:4 photo ends at 1500 x 2000. The limit is on the shorter side so that a long screenshot keeps the width its small print needs.
- **Kept exactly as sent:** PDFs, GIFs, HEIC, animations, files under 200 KB, images over 100 megapixels, what can't be decoded, and any photo that would not lose at least a fifth of its size. That last rule also keeps a photo from being encoded twice.
- **The picture is turned the way the phone says, and nothing written beside it is kept** except its colour profile: the place and the time it was taken are dropped.
- **A receipt sent twice is still recognized**, since its fingerprint is taken from the files as sent.

## Consequences

- The original is not kept. Measured on real receipts, three 12-megapixel photos went from 2-3.3 MB to 0.3-0.5 MB, with the print as legible.
- A PNG or WebP that is made smaller gets the jpg extension.
- The upload limits still apply to the file as sent.
- Photos stored before this stay as they are. Invoice attachments are not touched.

## Enforced by

- `backend/tests/test_photo_shrink.py`
