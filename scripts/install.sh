#!/usr/bin/env bash
# Installs Card Ledger for the current user and registers a systemd *user* service.
set -euo pipefail
cd "$(dirname "$0")/.."
APP_DIR="$(pwd)"

command -v python3 >/dev/null || { echo "python3 (3.11+) is required"; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)' || { echo "Python 3.11 or newer is required"; exit 1; }
command -v tesseract >/dev/null || echo "Note: for OCR of scanned statements run: sudo apt install tesseract-ocr poppler-utils"

python3 -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt

mkdir -p "$HOME/.config/systemd/user"
sed "s|@APP_DIR@|$APP_DIR|g" deploy/card-ledger.service > "$HOME/.config/systemd/user/card-ledger.service"
systemctl --user daemon-reload
systemctl --user enable --now card-ledger.service
loginctl enable-linger "$USER" 2>/dev/null || true

echo "Card Ledger is running. Open http://127.0.0.1:8080 to finish setup in your browser."
echo "Logs: journalctl --user -u card-ledger -f"
