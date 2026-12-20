# Deploying Card Ledger on a server

Apache terminates HTTPS and forwards `https://example.com/card/` to the app on `127.0.0.1:8080`.
`example.com` stands for **your own domain** and `/home/youruser/card-ledger` for your install path: replace both everywhere below.

**Contents:** [1 Requirements](#1-requirements) · [2 Install](#2-install-the-app) · [3 Run as a service](#3-run-it-as-a-service) ·
[4 Apache](#4-apache-reverse-proxy) · [5 HTTPS](#5-https-certificate) · [6 Google OAuth](#6-google-oauth-setup) ·
[7 First run](#7-first-run-wizard) · [8 Security](#8-security-checklist) · [9 Updating](#9-updating) · [10 Troubleshooting](#10-troubleshooting)

---

## 1. Requirements
- A Linux server with a public IP, and a domain (`example.com`) whose **A record points to that server**.
- Apache 2.4, Python **3.11+** with `venv`, and `git`.
- Optional, for scanned statements: `tesseract-ocr` and `poppler-utils`.
- A Google account (the mailbox that receives your statements).

```bash
sudo apt update
sudo apt install -y apache2 python3 python3-venv git certbot python3-certbot-apache
sudo apt install -y tesseract-ocr poppler-utils        # optional (OCR)
```

## 2. Install the app
```bash
git clone <repository-url> /home/youruser/card-ledger && cd /home/youruser/card-ledger
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
# optional, helps with PDFs that have damaged internal structure:
# .venv/bin/pip install pikepdf
mkdir -p instance && chmod 700 instance
chmod +x start.sh
```
`start.sh` holds all runtime settings. Leave it as it is unless you serve the app somewhere other than `/card`:

| Variable | Value | Meaning |
|---|---|---|
| `CCD_HOST` / `CCD_PORT` | `127.0.0.1` / `8080` | Listen on this machine only; Apache talks to it |
| `CCD_URL_PREFIX` | `/card` | The app lives under `https://example.com/card/` |
| `CCD_BEHIND_PROXY` | `1` | Trust Apache's forwarded IP / scheme / host |
| `CCD_SECURE_COOKIES` | `1` | Required because the site is served over HTTPS |

Quick check (leave it running, open a second terminal):
```bash
./start.sh
curl http://127.0.0.1:8080/healthz        # -> ok
```
Stop it with Ctrl+C before the next step. All data (database, encryption key, downloaded PDFs) lives in `instance/`.
Back this folder up (Settings → Backup & restore also works).

## 3. Run it as a service
**Option A, automatic** (creates a `cardledger` system user, installs and starts the service):
```bash
sudo ./scripts/install.sh
```

**Option B, manual**, running as your own user:
```bash
sudo tee /etc/systemd/system/card-ledger.service >/dev/null <<'UNIT'
[Unit]
Description=Card Ledger
After=network-online.target

[Service]
User=youruser
WorkingDirectory=/home/youruser/card-ledger
ExecStart=/home/youruser/card-ledger/start.sh
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now card-ledger
```
Useful commands: `systemctl status card-ledger`, `journalctl -u card-ledger -f`, `sudo systemctl restart card-ledger`.

## 4. Apache reverse proxy
```bash
sudo a2enmod proxy proxy_http headers rewrite ssl
```
Inside the **HTTPS** `<VirtualHost *:443>` for your domain (usually `/etc/apache2/sites-available/<site>-le-ssl.conf`):
```apache
RedirectMatch ^/card$ /card/

<Location "/card/">
    ProxyPass        http://127.0.0.1:8080/
    ProxyPassReverse http://127.0.0.1:8080/
    RequestHeader set X-Forwarded-Proto "https"
    RequestHeader set X-Forwarded-Host  "example.com"
</Location>
```
```bash
sudo apachectl configtest && sudo systemctl reload apache2
```
Check: `https://example.com/card/healthz` shows `ok`. The trailing slashes in `ProxyPass` matter.

## 5. HTTPS certificate
Google only accepts `https://` redirect URIs on a real domain (plain `http://` is allowed for `localhost` only, never for an IP address or a
public site). If the domain has no certificate yet:
```bash
sudo certbot --apache -d example.com
```

## 6. Google OAuth setup
The app reads your mail with the **read-only** Gmail scope (`gmail.readonly`). You create your own OAuth client; nothing is shared with anyone else.

### 6.1 Project and API
1. Open <https://console.cloud.google.com/> and create a project (e.g. "Card Ledger").
2. **APIs & Services → Library → Gmail API → Enable.**

### 6.2 OAuth consent screen (Google Auth Platform)
1. **User type: External.**
2. App name (e.g. "Card Ledger"), user support email and developer contact email.
3. **Authorized domains:** add `example.com` (the domain Google will accept redirect URIs on; you must own it).
4. **Data access / Scopes:** add `https://www.googleapis.com/auth/gmail.readonly`.
5. **Audience / Test users:** keep the publishing status on **Testing** and **add the Gmail address(es) that will sign in** as test users
   (up to 100). *If an address is not on this list, Google blocks sign-in with "Error 403: access_denied".*

### 6.3 OAuth client
1. **Credentials → Create credentials → OAuth client ID → Application type: Web application.**
2. **Authorized redirect URIs:** add exactly
   ```
   https://example.com/card/settings/gmail/callback
   ```
   (`https`, no trailing slash, exact spelling; the Gmail step in the app shows the URI it will use.)
   Authorized JavaScript origins are not needed.
3. Copy the **Client ID** and **Client secret**.

### 6.4 Connect in the app
In the wizard (or **Settings → Gmail**) enter the Gmail address, Client ID and Client secret, save, then **Connect to Google**. Because the app
is not verified by Google you will see *"Google hasn't verified this app"*:
**Advanced → Go to example.com (unsafe) → Continue**, then allow read-only access. This is expected for a personal app and works for
the test users you added.

### 6.5 Testing mode, 7-day tokens and verification
- In **Testing** mode Google expires the refresh token after **7 days**. Sync then stops with a "Reconnect" notice: use
  **Settings → Gmail → Connect** again (one click).
- To avoid weekly reconnects you can press **Publish app** on the consent screen (status *In production*). Gmail read access is a **restricted
  scope**, and full Google verification for restricted scopes is a heavy process (security assessment) not meant for personal projects.
  Without it, the app stays *unverified*: the warning screen above keeps appearing, Google caps unverified apps at 100 users, and tokens stop
  expiring after 7 days. Policies change, so check the current text on the consent screen page before you switch.
- Keep the app on Testing if you prefer the safer default and don't mind reconnecting weekly.

## 7. First run (wizard)
1. Open `https://example.com/card/`.
2. The first visit from the internet asks for a **setup token**:
   ```bash
   journalctl -u card-ledger | grep "Setup access token"
   ```
3. Follow the wizard: Gmail (section 6.4), bank profiles (PDF password rules, e.g. `{name4|upper}{dob_ddmm}`), your cards (last 4 digits;
   SBI prints only the last 2, which also match), sync interval, and the admin account.
4. Use **Settings → Synchronization → Gmail search query** to control which emails are read. Typing your own `after:YYYY/MM/DD` or `newer_than:90d` replaces the automatic date filter.
5. **Sync now**; anything uncertain lands in the review queue.

## 8. Security checklist
- Keep port 8080 bound to `127.0.0.1` and closed in the firewall: with `CCD_BEHIND_PROXY=1` a reachable port would let anyone spoof their address.
- This site holds financial data. Add a second layer in Apache for `/card/` (HTTP basic auth, an IP allow-list, or a VPN) in addition to the app login.
- Statement PDFs are stored decrypted in `instance/`: use disk encryption and keep `instance/` at mode 700.
- Never commit `instance/`, `.env`, client secrets or PDFs. The `.gitignore` already excludes them.
- The Google client secret and Gmail token are stored encrypted by the app, but a full backup contains the key, so protect backups.

## 9. Updating
```bash
cd /home/youruser/card-ledger
git pull
.venv/bin/pip install -r requirements.txt
sudo systemctl restart card-ledger        # database migrations run automatically on start
```
After a parser update, open each affected statement and press **Re-extract** (or **Retry extraction** for ones in review) to re-read its stored PDF with the new parser.

## 10. Troubleshooting
| Symptom | Likely cause and fix |
|---|---|
| Apache 503 / 502 on `/card/` | The service is not running (`systemctl status card-ledger`) or `ProxyPass` points at the wrong port |
| Page loads without styling, links go to `/` | `CCD_URL_PREFIX` not `/card` (start the app with `./start.sh`, not `python run.py`), or `ProxyPass` lacks trailing slashes |
| Login loops back to the login page | `CCD_SECURE_COOKIES=1` while opening the site over plain `http://`; use HTTPS |
| `redirect_uri_mismatch` | The URI in Google Cloud differs from `https://example.com/card/settings/gmail/callback` (scheme, spelling, trailing slash) |
| `Error 403: access_denied` / "app not verified, access blocked" | Your Gmail address is not in **Test users** (6.2 step 5) |
| `invalid_grant` or "Reconnect" after a few days | Testing-mode token expired (6.5): reconnect |
| Setup asks for a token | Expected from the internet: `journalctl -u card-ledger \| grep "Setup access token"` |
| Statement in review: "PDF decryption failed" | Wrong or missing bank password; or a damaged PDF: `pip install pikepdf` and retry |
| Statement in review: "Unknown card" | Add the card with its last 4 digits (SBI: last 2 also match), then Retry |
| Scanned statement not read | `sudo apt install tesseract-ocr poppler-utils` |
