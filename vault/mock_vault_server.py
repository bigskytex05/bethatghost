from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib import error, request


def send_email_via_resend(to_email: str, subject: str, body: str) -> str:
    api_key = os.getenv("RESEND_API_KEY")
    from_email = os.getenv("FROM_EMAIL")
    if not api_key or not from_email:
        raise RuntimeError("Missing RESEND_API_KEY or FROM_EMAIL.")

    payload = json.dumps(
        {
            "from": from_email,
            "to": [to_email],
            "subject": subject,
            "text": body,
        }
    ).encode("utf-8")
    req = request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "bethatghost-orchestrator/1.0",
        },
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=15) as resp:
            raw = resp.read()
            data = json.loads(raw.decode("utf-8")) if raw else {}
            email_id = data.get("id", "unknown")
            return f"resend accepted id={email_id}"
    except error.HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Resend HTTP {exc.code}: {body_text}") from exc


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/execute":
            self.send_response(404)
            self.end_headers()
            return

        content_len = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(content_len) if content_len else b"{}"
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            payload = {}

        action = payload.get("action", "unknown")
        recipient = payload.get("recipient", "unknown")
        channel = payload.get("channel", "unknown")
        message_body = payload.get("body", "Test message from bethatghost orchestrator")
        subject = payload.get("subject", "bethatghost orchestrator test")

        try:
            if action == "send_message" and channel == "email" and "@" in str(recipient):
                summary = send_email_via_resend(str(recipient), str(subject), str(message_body))
            else:
                summary = (
                    f"mock-vault executed action={action} recipient={recipient} "
                    f"channel={channel}"
                )
            response = json.dumps({"summary": summary}).encode("utf-8")
            self.send_response(200)
        except Exception as exc:
            response = json.dumps({"error": str(exc)}).encode("utf-8")
            self.send_response(502)

        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def log_message(self, *_: object) -> None:
        return


def main() -> None:
    host = os.getenv("VAULT_HOST", "127.0.0.1")
    port = int(os.getenv("VAULT_PORT", "8080"))
    server = HTTPServer((host, port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
