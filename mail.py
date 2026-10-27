"""Sending email (password reset links) through Brevo's web API.

Needs BREVO_API_KEY and MAIL_FROM (a sender address verified in Brevo). Without them, email is off and
the sign-in page tells people to ask the admin instead. It's a web API rather than SMTP because Render's
free plan blocks SMTP.
"""
import html
import json
import os
import threading
import urllib.request

API_KEY = os.environ.get("BREVO_API_KEY", "").strip()
SENDER = os.environ.get("MAIL_FROM", "").strip()
SENDER_NAME = os.environ.get("MAIL_FROM_NAME", "Hire Standards").strip()
API_URL = os.environ.get("BREVO_URL", "https://api.brevo.com/v3/smtp/email")
ENABLED = bool(API_KEY and SENDER)


def send(to_email, to_name, subject, text, html_body):
    payload = {
        "sender": {"name": SENDER_NAME, "email": SENDER},
        "to": [{"email": to_email, "name": to_name or to_email}],
        "subject": subject, "textContent": text, "htmlContent": html_body,
    }
    req = urllib.request.Request(API_URL, data=json.dumps(payload).encode(), method="POST",
                                 headers={"api-key": API_KEY, "Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        r.read()


def send_later(*args):
    """Send in the background, so the page answers just as fast whether or not the account exists."""
    def run():
        try:
            send(*args)
        except Exception as e:  # shows in the server's logs (Render → Logs)
            print(f"Sending email to {args[0]} failed: {e}", flush=True)
    threading.Thread(target=run, daemon=True).start()


def reset_email(name, link, minutes):
    hello = f"Hi {name}," if name else "Hi,"
    text = (f"{hello}\n\nSomeone (hopefully you) asked to reset your Hire Standards password. "
            f"Open this link to choose a new one. It works once, for {minutes} minutes:\n\n{link}\n\n"
            "If you didn't ask for this, ignore this email; your password stays the same.")
    body = (f"<p>{html.escape(hello)}</p><p>Someone (hopefully you) asked to reset your Hire Standards password.</p>"
            f'<p><a href="{html.escape(link)}" style="display:inline-block;padding:10px 18px;border-radius:10px;'
            f'background:#b4489c;color:#fff;text-decoration:none;font-weight:600">Choose a new password</a></p>'
            f"<p>The link works once, for {minutes} minutes. If you didn't ask for this, ignore this email; "
            "your password stays the same.</p>")
    return "Reset your Hire Standards password", text, body
