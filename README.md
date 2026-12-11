# Card Ledger

Self-hosted dashboard for Indian credit card statements. It reads statement emails from Gmail (read-only), unlocks
the password-protected PDFs, extracts due amounts and transactions, and shows everything in one place.
All processing happens on your machine. No cloud services, no AI APIs.

> Screenshots: _add `docs/dashboard.png`, `docs/setup.png` here._

## Features
- Browser-based setup wizard (Gmail, banks, cards, sync, admin account) and a full Settings area
- Gmail sync every 60 minutes (configurable), no overlapping runs, each attachment imported once
- Per-bank password rules: fixed password or template (`{name4|upper}{dob_ddmm}`), stored encrypted
- Text extraction with Tesseract OCR fallback; per-bank parsers with a shared label-driven engine
- Review queue for anything uncertain (unknown bank/card, wrong password, missing amount or due date, duplicates)
- Dashboard, statement history, payment tracking (partial, scheduled, voidable), audit trail
- Reports with Chart.js, CSV and PDF export; backup/restore with integrity checks

## Requirements
Linux, Python 3.11+, and optionally `tesseract-ocr` + `poppler-utils` for scanned statements.

## Install (Linux, systemd user service)
```bash
git clone <your-repo-url> card-ledger && cd card-ledger
./scripts/install.sh
```
Open http://127.0.0.1:8080 and follow the wizard. Manual run: `make install && make run`.

## Docker
```bash
docker compose up -d --build
```
The port is published on 127.0.0.1 only. If you open setup from another machine, the wizard asks for a token printed in
`docker compose logs`.

## Gmail API setup
1. Google Cloud Console: create a project and enable the **Gmail API**.
2. OAuth consent screen: External, add yourself as a test user.
3. Credentials: **OAuth client ID → Web application**; add the redirect URI shown on the wizard's Gmail step
   (normally `http://127.0.0.1:8080/settings/gmail/callback`).
4. Paste the client ID and secret into step 2 and press **Connect to Google**. Scope requested: `gmail.readonly`.

Use the same host in your browser as in the redirect URI (127.0.0.1 vs localhost matters).
Tokens for apps left in "Testing" expire after 7 days; publish the consent screen "In production" to avoid that.

## Security
Localhost binding, Argon2id, CSRF, secure session handling, login rate limiting, CSP without inline scripts, encrypted
secrets at rest. See [SECURITY.md](SECURITY.md). Statement PDFs are stored decrypted, so use disk encryption.
Never expose the app to the internet without a VPN or HTTPS reverse proxy.

## Backups
Settings → Backup & restore. Standard backups hold the database and PDFs, never secrets. A *full* backup adds the
encryption key and tokens, encrypted with your passphrase. Restore verifies checksums first.

## Troubleshooting
- *Statement in review: "Password not configured"* → set the rule on the bank profile, or retry with the password once.
- *"Unknown card"* → add the card with its last four digits, then Retry.
- *Gmail "Reconnect"* → token expired/revoked; reconnect in Settings → Gmail.
- *OCR failed* → install `tesseract-ocr` and `poppler-utils`.
- Logs: `journalctl --user -u card-ledger -f` or Settings → Logs.

## Parser accuracy
Bank parsers use label-based patterns for commonly seen layouts and are tested on **synthetic** statements only.
Real statement formats vary and change; verify imported values, use the **Test** button on a bank profile with a
sample PDF, and add custom labels in the profile if a field is missed. Contributions of improved patterns are welcome.

## Development
`make dev && make test && make lint`. Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
Schema changes need an Alembic migration (see CONTRIBUTING.md).

## License
MIT
