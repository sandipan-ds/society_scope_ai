"""One-time OAuth 2.0 setup for Society Google Calendar & Google Meet.

Prereq:
  Download your Desktop App OAuth client JSON from Google Cloud Console
  (with Google Calendar API enabled and mycoopsoc@gmail.com added as a Test User)
  and save it to:
    data/app_state/google_client_secret.json

Usage (from repo root):
  python scripts/setup_google_calendar.py

Opens your browser to sign in as mycoopsoc@gmail.com and saves the refresh
token to data/app_state/google_calendar_token.json.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import secrets
import sys
import threading
import urllib.parse
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config.settings import get_settings  # noqa: E402

SCOPE = "https://www.googleapis.com/auth/calendar"


def _pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def main() -> int:
    s = get_settings()
    secret_path = s.google_client_secret_path
    token_path = s.google_token_path

    if not secret_path.exists():
        print(f"ERROR: Missing OAuth client file: {secret_path}")
        print("Download your Desktop App OAuth JSON from Google Cloud Console and save it there.")
        return 1

    raw = json.loads(secret_path.read_text(encoding="utf-8"))
    block = raw.get("installed") or raw.get("web") or raw
    client_id = block["client_id"]
    client_secret = block["client_secret"]
    auth_uri = block.get("auth_uri", "https://accounts.google.com/o/oauth2/auth")
    token_uri = block.get("token_uri", "https://oauth2.googleapis.com/token")

    result: dict[str, str | None] = {"code": None, "error": None}
    done = threading.Event()

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            result["code"] = qs.get("code", [None])[0]
            result["error"] = qs.get("error", [None])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = (
                "<h2>Google Calendar connected!</h2><p>You can close this tab and return to the terminal.</p>"
                if result["code"]
                else f"<h2>Authorization failed: {result['error']}</h2>"
            )
            self.wfile.write(msg.encode("utf-8"))
            done.set()

        def log_message(self, format, *args):  # noqa: A002
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), CallbackHandler)
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}"
    verifier, challenge = _pkce_pair()

    params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "login_hint": s.society_email,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    url = f"{auth_uri}?{params}"

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"Opening browser to authorize Google Calendar for {s.society_email}...")
    print(f"If it doesn't open automatically, visit:\n{url}\n")
    webbrowser.open(url)

    if not done.wait(timeout=180):
        server.shutdown()
        print("ERROR: Timed out waiting for Google OAuth sign-in.")
        return 1
    server.shutdown()

    if not result["code"]:
        print(f"ERROR: Google returned error: {result['error']}")
        return 1

    resp = httpx.post(
        token_uri,
        data={
            "code": result["code"],
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        },
        timeout=30.0,
    )
    resp.raise_for_status()
    tok = resp.json()
    now_ts = datetime.now(timezone.utc).timestamp()
    tok["expires_at"] = now_ts + int(tok.get("expires_in", 3600))

    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(json.dumps(tok, indent=2), encoding="utf-8")
    print(f"Saved token to {token_path}")
    print("Google Calendar + Google Meet integration is now active!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
