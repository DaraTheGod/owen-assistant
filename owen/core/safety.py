"""Safety levels for tools, and the action log."""
from __future__ import annotations

import datetime as dt
import json
from enum import Enum
from pathlib import Path

from owen.core.config import DATA


class Safety(str, Enum):
    AUTO = "auto"        # just do it
    NOTIFY = "notify"    # say what you're doing, then do it
    CONFIRM = "confirm"  # read the exact action aloud, wait for a spoken "yes" (default no)


YES_WORDS = {"yes", "yeah", "yep", "yup", "sure", "confirm", "confirmed", "do it",
             "go ahead", "affirmative", "please do", "yes please", "correct"}
NO_WORDS = {"no", "nope", "cancel", "stop", "don't", "do not", "abort", "never mind", "nevermind"}


def is_yes(text: str | None) -> bool:
    """Strict: only a clear yes counts. Anything containing a no word is no."""
    if not text:
        return False
    t = " ".join(text.lower().replace(",", " ").replace(".", " ").replace("!", " ").split())
    words = t.split()
    if any(w in NO_WORDS for w in words) or any(p in t for p in NO_WORDS if " " in p):
        return False
    return t in YES_WORDS or any(t.startswith(y + " ") for y in YES_WORDS)


def log_action(level: Safety, tool: str, summary: str, outcome: str,
               path: Path | None = None) -> None:
    """Every notify/confirm action goes to data/actions.log. Arguments are summarised, never raw secrets."""
    if level == Safety.AUTO:
        return
    path = path or DATA / "actions.log"
    path.parent.mkdir(exist_ok=True)
    rec = {"ts": dt.datetime.now().isoformat(timespec="seconds"), "level": level.value,
           "tool": tool, "action": summary[:300], "outcome": outcome}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
