#!/usr/bin/env bash
# Installs Card Ledger as a system service running as an unprivileged user.
# Run as root (sudo ./scripts/install.sh). Edit CCD_URL_PREFIX and the other CCD_* settings in start.sh if you do not use /card.
set -euo pipefail
cd "$(dirname "$0")/.."
APP_DIR="$(pwd)"
RUN_USER="${CCD_RUN_USER:-cardledger}"

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo ./scripts/install.sh"; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)' || { echo "Python 3.11+ required"; exit 1; }
command -v tesseract >/dev/null || echo "Note: for OCR of scanned statements: apt install tesseract-ocr poppler-utils"

id "$RUN_USER" >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$RUN_USER"
python3 -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt
mkdir -p instance
chmod +x "$APP_DIR/start.sh"
chown -R "$RUN_USER":"$RUN_USER" "$APP_DIR"
chmod 700 instance

sed -e "s|@APP_DIR@|$APP_DIR|g" -e "s|@RUN_USER@|$RUN_USER|g" deploy/card-ledger.service > /etc/systemd/system/card-ledger.service
systemctl daemon-reload
systemctl enable --now card-ledger

echo "Card Ledger is running on 127.0.0.1:8080 (served under /card). Configure Apache (docs/APACHE.md), then open https://YOUR-DOMAIN/card/"
echo "Setup token:  journalctl -u card-ledger | grep 'Setup access token'"
