"""Modes: focus (DND + music + Pomodoro), gaming (quiet), and personality tone."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from owen.skills.base import Tool, tool

log = logging.getLogger(__name__)

TONES: dict[str, str] = {
    "normal": "",
    "brief": "Tone mode: brief. Answer in one short sentence whenever you can.",
    "friendly": "Tone mode: friendly. Be warm and a little playful.",
    "formal": "Tone mode: formal. Be polite and professional, no jokes.",
    "funny": "Tone mode: funny. Add light humour, but still do the task.",
    "coach": "Tone mode: coach. Be encouraging and push the user to keep going.",
}


@dataclass
class ModeState:
    focus: bool = False
    gaming: bool = False
    tone: str = "normal"
    pomodoro: asyncio.Task | None = field(default=None, repr=False)

    @property
    def quiet(self) -> bool:
        """True when proactive chatter (alerts, briefings) should stay silent."""
        return self.focus or self.gaming


STATE = ModeState()


def tone_line() -> str:
    """Extra system-prompt line for the current tone (empty for normal)."""
    return TONES.get(STATE.tone, "")


def set_tone(name: str) -> str:
    key = name.lower().strip()
    for t in TONES:
        if t in key:
            STATE.tone = t
            return "Back to my normal tone." if t == "normal" else f"Okay, {t} mode."
    return f"I know these tones: {', '.join(TONES)}."


async def pomodoro(events, work_min: float = 25, break_min: float = 5, rounds: int = 4) -> None:
    """Announce work/break switches through the reminder event (voice + toast)."""
    for i in range(1, rounds + 1):
        await asyncio.sleep(work_min * 60)
        last = i == rounds
        label = "focus session done, nice work" if last else f"round {i} done, take a {break_min:g} minute break"
        await events.publish("reminder", label=label, timer_id=0)
        if last:
            break
        await asyncio.sleep(break_min * 60)
        await events.publish("reminder", label=f"break over, starting round {i + 1}", timer_id=0)


def _stop_pomodoro() -> None:
    if STATE.pomodoro and not STATE.pomodoro.done():
        STATE.pomodoro.cancel()
    STATE.pomodoro = None


def setup(context: dict) -> list[Tool]:
    events = context.get("events")

    async def focus_mode(on: bool = True, minutes: int | None = None, music: str | None = None) -> str:
        if not on:
            STATE.focus = False
            _stop_pomodoro()
            return "Focus mode off."
        STATE.focus = True
        parts = ["Focus mode on. I'll stay quiet unless you call me."]
        from owen.skills import laptop
        await asyncio.to_thread(laptop.quick_setting, "do not disturb")
        parts.append("Do not disturb settings are open; switch it on there.")
        if music:
            from owen.skills import web
            await asyncio.to_thread(web.play_on_youtube, music)
            parts.append(f"Playing {music}.")
        if events is not None:
            _stop_pomodoro()
            work = minutes or 25
            STATE.pomodoro = asyncio.create_task(pomodoro(events, work_min=work))
            parts.append(f"Pomodoro started: {work} minutes, then a break.")
        return " ".join(parts)

    async def gaming_mode(on: bool = True) -> str:
        STATE.gaming = on
        return "Gaming mode on. No alerts until you turn it off." if on else "Gaming mode off."

    async def tone_mode(tone: str) -> str:
        return set_tone(tone)

    async def current_mode() -> str:
        bits = [m for m, v in (("focus", STATE.focus), ("gaming", STATE.gaming)) if v]
        return f"Modes on: {', '.join(bits) or 'none'}. Tone: {STATE.tone}."

    return [
        tool("focus_mode", "Turn focus mode on or off: do-not-disturb, optional music, Pomodoro timer.",
             {"on": {"type": "boolean"}, "minutes": {"type": "integer", "description": "Work block length"},
              "music": {"type": "string", "description": "e.g. 'lofi', only if the user asked for music"}})(
            focus_mode),
        tool("gaming_mode", "Turn gaming mode on or off (no alerts or chatter).",
             {"on": {"type": "boolean"}})(gaming_mode),
        tool("tone_mode", f"Change how Owen talks: {', '.join(TONES)}.",
             {"type": "object", "properties": {"tone": {"type": "string"}}, "required": ["tone"]})(tone_mode),
        tool("current_mode", "Which modes and tone are active.")(current_mode),
    ]
