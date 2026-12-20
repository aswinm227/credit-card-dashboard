#!/usr/bin/env bash
cd "$(dirname "$0")"
export CCD_HOST=127.0.0.1
export CCD_PORT=8080
export CCD_URL_PREFIX=/card
export CCD_BEHIND_PROXY=1
export CCD_SECURE_COOKIES=1
exec .venv/bin/python run.py
