"""Telegram Desktop: open a chat by name, send a message (send always needs a spoken "yes").

Works like a person would: bring Telegram to the front, type the name in the chat search, press Enter.
Message text is never logged here; the safety prompt reads it back once.
"""
from __future__ import annotations

import asyncio
import logging
import time

from owen.core.safety import Safety
from owen.skills import _input, _win, system
from owen.skills.base import Tool, tool

log = logging.getLogger(__name__)


def bring_up() -> bool:
    """Focus Telegram, starting it if needed. Returns False if it can't be found."""
    hit = _win.find_window("telegram")
    if not hit:
        try:
            if not system.open_installed_app("telegram"):
                system.launch("tg://")
        except OSError:
            return False
        for _ in range(20):                  # wait up to ~4 s for the window
            time.sleep(0.2)
            hit = _win.find_window("telegram")
            if hit:
                break
    if not hit:
        return False
    _win.focus(hit[0])
    time.sleep(0.4)
    return True


def open_chat(contact: str) -> str:
    contact = contact.strip()
    if not contact:
        return "Which chat should I open?"
    if not bring_up():
        return "I couldn't open Telegram. Is it installed?"
    _input.tap("esc", 2)                     # close any open chat -> focus goes to the chat search
    time.sleep(0.3)
    _input.type_text(contact)
    time.sleep(1.0)                          # let search results appear
    _input.tap("enter")
    time.sleep(0.6)
    return f"Opened your chat with {contact}."


def send(contact: str, message: str) -> str:
    if not message.strip():
        return "What should the message say?"
    opened = open_chat(contact)
    if not opened.startswith("Opened"):
        return opened
    _input.type_text(message)
    time.sleep(0.2)
    _input.tap("enter")
    return f"Sent to {contact} on Telegram."


def setup(context: dict) -> list[Tool]:
    async def open_t(contact: str) -> str:
        return await asyncio.to_thread(open_chat, contact)

    async def send_t(contact: str, message: str) -> str:
        return await asyncio.to_thread(send, contact, message)

    return [
        tool("open_telegram_chat", "Open a Telegram chat by the contact's or group's name.",
             {"contact": {"type": "string"}}, safety=Safety.NOTIFY,
             describe=lambda a: f"Opening Telegram chat with {a.get('contact')}")(open_t),
        tool("send_telegram", "Send a Telegram message to a contact (asks the user to confirm first).",
             {"contact": {"type": "string"}, "message": {"type": "string"}}, safety=Safety.CONFIRM,
             describe=lambda a: f"Send \"{a.get('message')}\" to {a.get('contact')} on Telegram",
             log=lambda a: f"Send a Telegram message to {a.get('contact')}")(send_t),
    ]
