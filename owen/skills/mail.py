"""Email drafts in Gmail or Outlook on the web. Owen only fills in the compose window; you press Send.

Sending without a human click would be a 🔴 action and needs API credentials (Phase 4b, asked first).
"""
from __future__ import annotations

import urllib.parse

from owen.core.safety import Safety
from owen.skills.base import Tool, tool
from owen.skills.web import open_in_chrome

COMPOSE = {
    "gmail": "https://mail.google.com/mail/?view=cm&fs=1&to={to}&su={subject}&body={body}",
    "outlook": "https://outlook.live.com/mail/0/deeplink/compose?to={to}&subject={subject}&body={body}",
}


def compose_url(service: str, to: str = "", subject: str = "", body: str = "") -> str:
    q = urllib.parse.quote
    service = "outlook" if "outlook" in service.lower() or "hotmail" in service.lower() else "gmail"
    return COMPOSE[service].format(to=q(to.strip()), subject=q(subject.strip()), body=q(body.strip()))


def draft_email(to: str = "", subject: str = "", body: str = "", service: str = "gmail") -> str:
    open_in_chrome(compose_url(service, to, subject, body))
    where = "Outlook" if "outlook" in compose_url(service) else "Gmail"
    who = f" to {to}" if to.strip() else ""
    return f"I've opened a {where} draft{who}. Have a look and press Send when you're happy."


def setup(context: dict) -> list[Tool]:
    return [
        tool("draft_email", "Open an email draft in Gmail (default) or Outlook web for the user to review "
             "and send. service is 'gmail' or 'outlook'. Never claims the email was sent.",
             {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"},
              "service": {"type": "string"}}, safety=Safety.NOTIFY,
             describe=lambda a: f"Opening an email draft to {a.get('to') or 'nobody yet'}",
             log=lambda a: f"Email draft to {a.get('to') or '-'} ({a.get('service') or 'gmail'})")(draft_email),
    ]
