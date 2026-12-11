"""Thin Gmail API wrapper (read-only scope). Tokens/secrets are never logged."""
import base64
import json
import logging
import os
import time

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from ..services import settings

log = logging.getLogger(__name__)
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


class GmailAuthError(Exception):
    """OAuth is missing, expired, or revoked: the user must reconnect."""


def _client_config() -> dict:
    cid, secret = settings.get("gmail_client_id"), settings.get_secret("gmail_client_secret")
    if not cid or not secret:
        raise GmailAuthError("Enter the OAuth client ID and secret first")
    return {"web": {"client_id": cid, "client_secret": secret,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token"}}


def build_flow(redirect_uri: str) -> Flow:
    if redirect_uri.startswith(("http://localhost", "http://127.0.0.1")):
        os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")  # loopback only
    return Flow.from_client_config(_client_config(), scopes=SCOPES, redirect_uri=redirect_uri)


def save_credentials(creds: Credentials) -> None:
    settings.set_secret("gmail_token", creds.to_json())


def load_credentials() -> Credentials:
    raw = settings.get_secret("gmail_token")
    if not raw:
        raise GmailAuthError("Gmail is not connected")
    creds = Credentials.from_authorized_user_info(json.loads(raw), SCOPES)
    if not creds.valid:
        if creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError as exc:
                raise GmailAuthError("Google rejected the saved login. Reconnect Gmail.") from exc
            save_credentials(creds)
        else:
            raise GmailAuthError("Saved Gmail login expired. Reconnect Gmail.")
    return creds


def disconnect() -> None:
    settings.set_secret("gmail_token", "")


def is_connected() -> bool:
    return bool(settings.get("gmail_token"))


def _retry(fn, attempts: int = 4):
    delay = 1.0
    for i in range(attempts):
        try:
            return fn()
        except HttpError as exc:
            status = getattr(exc.resp, "status", 0)
            if status in (401, 403) and "rateLimit" not in str(exc):
                raise GmailAuthError("Gmail denied access. Reconnect Gmail.") from exc
            if status in (429, 500, 502, 503, 504) and i < attempts - 1:
                time.sleep(delay)
                delay *= 2
                continue
            raise


class GmailClient:
    def __init__(self, creds: Credentials | None = None):
        self.service = build("gmail", "v1", credentials=creds or load_credentials(), cache_discovery=False)

    def profile_email(self) -> str:
        return _retry(lambda: self.service.users().getProfile(userId="me").execute())["emailAddress"]

    def search(self, query: str, limit: int) -> list[str]:
        ids, token = [], None
        while len(ids) < limit:
            size, tok = min(100, limit - len(ids)), token
            resp = _retry(lambda size=size, tok=tok: self.service.users().messages().list(
                userId="me", q=query, maxResults=size, pageToken=tok).execute())
            ids += [m["id"] for m in resp.get("messages", [])]
            token = resp.get("nextPageToken")
            if not token:
                break
        return ids[:limit]

    def get_message(self, msg_id: str) -> dict:
        """Returns {id, sender, subject, attachments:[{key, attachment_id, filename, mime}]}"""
        msg = _retry(lambda: self.service.users().messages().get(userId="me", id=msg_id, format="full").execute())
        headers = {h["name"].lower(): h["value"] for h in msg["payload"].get("headers", [])}
        atts: list[dict] = []

        def walk(part):
            fn, body = part.get("filename", ""), part.get("body", {})
            if fn and body.get("attachmentId"):
                atts.append({"key": f"{msg_id}:{part.get('partId', '0')}:{fn}", "attachment_id": body["attachmentId"],
                             "filename": fn, "mime": part.get("mimeType", "")})
            for sub in part.get("parts", []) or []:
                walk(sub)

        walk(msg["payload"])
        return {"id": msg_id, "sender": headers.get("from", ""), "subject": headers.get("subject", ""),
                "attachments": atts}

    def get_attachment(self, msg_id: str, attachment_id: str) -> bytes:
        resp = _retry(lambda: self.service.users().messages().attachments().get(
            userId="me", messageId=msg_id, id=attachment_id).execute())
        return base64.urlsafe_b64decode(resp["data"])
