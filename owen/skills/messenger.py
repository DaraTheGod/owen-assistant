"""Facebook Messenger: open a chat by name, send a message (send always needs a spoken "yes").

Uses the Messenger desktop app if it's installed, otherwise messenger.com in Chrome.
Message text is never logged here; the safety prompt reads it back once.
"""
from __future__ import annotations

import asyncio
import logging
import time

from owen.core.safety import Safety
from owen.skills import _input, _win, system, web
from owen.skills.base import Tool, tool

log = logging.getLogger(__name__)


def bring_up() -> bool:
    """Focus Messenger (app or browser tab), starting it if needed."""
    hit = _win.find_window("messenger")
    if not hit:
        try:
            if not system.open_installed_app("messenger"):
                web.open_in_chrome("https://www.messenger.com")
        except OSError:
            return False
        for _ in range(30):                  # wait up to ~6 s for the window
            time.sleep(0.2)
            hit = _win.find_window("messenger")
            if hit:
                break
    if not hit:
        return False
    _win.focus(hit[0])
    time.sleep(0.5)
    return True


def open_chat(contact: str) -> str:
    contact = contact.strip()
    if not contact:
        return "Which chat should I open?"
    if not bring_up():
        return "I couldn't open Messenger."
    _input.hotkey("ctrl", "k")               # Messenger's "search chats" shortcut
    time.sleep(0.5)
    _input.type_text(contact)
    time.sleep(1.2)                          # let search results appear
    _input.tap("enter")
    time.sleep(0.8)
    return f"Opened your Messenger chat with {contact}."


def send(contact: str, message: str) -> str:
    if not message.strip():
        return "What should the message say?"
    opened = open_chat(contact)
    if not opened.startswith("Opened"):
        return opened
    _input.type_text(message)
    time.sleep(0.2)
    _input.tap("enter")
    return f"Sent to {contact} on Messenger."


def setup(context: dict) -> list[Tool]:
    async def open_m(contact: str) -> str:
        return await asyncio.to_thread(open_chat, contact)

    async def send_m(contact: str, message: str) -> str:
        return await asyncio.to_thread(send, contact, message)

    return [
        tool("open_messenger_chat", "Open a Facebook Messenger chat by the person's or group's name.",
             {"contact": {"type": "string"}}, safety=Safety.NOTIFY,
             describe=lambda a: f"Opening Messenger chat with {a.get('contact')}")(open_m),
        tool("send_messenger", "Send a Facebook Messenger message to a person (asks the user to confirm first).",
             {"contact": {"type": "string"}, "message": {"type": "string"}}, safety=Safety.CONFIRM,
             describe=lambda a: f"Send \"{a.get('message')}\" to {a.get('contact')} on Messenger",
             log=lambda a: f"Send a Messenger message to {a.get('contact')}")(send_m),
    ]
