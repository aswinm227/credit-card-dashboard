# Card Ledger

Self-hosted dashboard for Indian credit card statements. It reads statement emails from Gmail (read-only), unlocks
the password-protected PDFs, extracts due amounts and transactions, and shows everything in one place.
All processing happens on your machine. No cloud services, no AI APIs.

## Features
- Browser-based setup wizard (Gmail, banks, cards, sync, admin account) and a full Settings area
- Gmail sync every 60 minutes (configurable), no overlapping runs, each attachment imported once
- Per-bank password rules: fixed password or template (`{name4|upper}{dob_ddmm}`), stored encrypted
- Text extraction with Tesseract OCR fallback; per-bank parsers with a shared label-driven engine
- Review queue for anything uncertain (unknown bank/card, wrong password, missing amount or due date, duplicates)
- Dashboard, statement history, payment tracking (partial, scheduled, voidable), audit trail
- Reports with Chart.js, CSV and PDF export; backup/restore with integrity checks

## Requirements
Linux, Python 3.11+ (service install: `sudo ./scripts/install.sh`, or follow [docs/DEPLOY.md](docs/DEPLOY.md)), and optionally `tesseract-ocr` + `poppler-utils` for scanned statements.

## Install (Linux, systemd service)
```bash
git clone <repository-url> card-ledger && cd card-ledger
sudo ./scripts/install.sh
```
Open the site (or http://127.0.0.1:8080 if not proxied) and follow the wizard. Manual run: `make install && make run`.

## Deploying on a server (Apache at /card)
Full step-by-step guide, including Apache, systemd and the Google OAuth setup: **[docs/DEPLOY.md](docs/DEPLOY.md)**.
Quick start once the venv exists: `./start.sh` (listens on 127.0.0.1:8080, served under `/card`).

## Docker
```bash
docker compose up -d --build
```
The port is published on 127.0.0.1 only. If you open setup from another machine, the wizard asks for a token printed in
`docker compose logs`.

## Gmail API setup
Needs a Google Cloud project with the Gmail API, an OAuth consent screen (External, **Testing**, your account added as a
test user) and a Web-application OAuth client whose redirect URI is `https://<your-domain>/card/settings/gmail/callback`.
Google requires a public HTTPS domain for that URI. Details and troubleshooting: [docs/DEPLOY.md](docs/DEPLOY.md#6-google-oauth-setup).
Scope requested: `gmail.readonly`.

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
ICICI (Amazon Pay), IDFC FIRST, SBI Card and Axis (ACE) have dedicated parsers tested against real statements (see
`tests/fixtures`, personal data removed). Other banks use label-based patterns for commonly seen layouts and are tested on
synthetic statements only. Real formats vary and change; verify imported values, use the **Test** button on a bank profile
with a sample PDF, and add custom labels in the profile if a field is missed. Contributions of improved patterns are welcome.

## Development
`make dev && make test && make lint`. Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
Schema changes need an Alembic migration (see CONTRIBUTING.md).

## License
MIT
