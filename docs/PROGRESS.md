# Owen — progress

Last updated: 2026-12-17 · Tests: **300 passed** · Spec: [PLAN.md](PLAN.md) (§15 = phases)

## Build phases (PLAN §15)

| Phase | What | Status | Commit(s) |
|---|---|---|---|
| 1 | Talking core, glow overlay, tray, `--text`, autostart | ✅ done | cfde180 |
| 2 | Router, skills, safety levels, system/web skills, Control Center | ✅ done | cfde180, f79dcd6 |
| 3 | Background tasks, coding agent hand-off, dev/git tools | ✅ done | 77305f9 |
| 4 | Telegram (confirm), Gmail/Outlook drafts, Spotify, scroll/keys | ✅ done | 4dd2209 |
| 5 | UI Automation, vision, Settings, Playwright browser, shell | ✅ done | 977b132, b66ebe8, 9bb6ef2 |
| 6 | Long-term memory (remember / forget / what do you remember) | ✅ done | 0c61e7d |
| 7 | More skills: search, to-dos/reminders, laptop, briefing, calendar, translate, docs, dev, modes | ✅ done | c739ff3 |
| 8 | Routines & learning new skills (§14c): `owen/skills/routines.py` (SQLite `data/routines.db`), create/list/rename/delete(🔴)/run by voice, saying a routine's name runs it, `learn_skill` records a task once and saves a recipe with parameters (replay falls back to the AI loop on a failed step), same safety levels; Control Center "Routines" page | ✅ done | see Git |
| 9 | Proactive alerts (§14d) — silent when `modes.STATE.quiet` | ⬜ todo | |
| 10 | Optional Rust upgrades (only after measuring) | ⬜ optional | |

Voice fixes between phases: 7da8326, 8bf6db8, 6d97e56, eefdbd8, 633eccc, plus the listening/follow-up fix
(stt_model auto = large-v3-turbo on GPU, hotwords, "Open it." after Owen's question is no longer echo,
"open my"/"open it" no longer hit the fast path, persona reads mis-hearings by sound and context).

## The user's list (given after Phase 7)

| # | Item | Status | Commit |
|---|---|---|---|
| 1 | Hear my English better | ✅ done | ebb6b9a |
| 2 | Don't rush; wait and listen | ✅ done | ebb6b9a |
| 3 | No spoken reply for simple actions (chime instead) | ✅ done | 80529a2 |
| 4 | Smoother scrolling | ✅ done | 5cc28f6 |
| 5 | Read the screen instantly | ✅ done | eac96ef |
| 6 | Click/type/search in the right in-app search box, never Windows search | ✅ done | b12c614 |
| 8 | Multi-step actions: make a plan, do it step by step, ask when unsure | ✅ done — `plan_task` (owen/skills/planner.py): smart model plans ≤6 steps, a sub-agent runs each step with the same safety levels, stops on a question / stuck / declined 🔴; optional background job | 2030da7 |
| 7 | Works in the installed app (not only when run from VS Code) | ⬜ todo (with #10) | |
| 9 | "Do anything I can do on my laptop, safely, ask back when unsure" | 🟡 ongoing goal — covered by #8 plus phases 8–9 | |
| 10 | setup.exe installer (start with Windows + on/off toggle) | ⬜ todo — **needs OK to install PyInstaller**; Inno Setup also needed | |

## Next steps, in order
1. Phase 9: proactive alerts (battery 15%, build finished, VIP Telegram), quiet in focus/gaming.
2. Items 7 + 10: package with PyInstaller + Inno Setup, test the installed build (paths, data dir, mic,
   UIA permissions, autostart toggle), fix what breaks there.
3. Phase 10 only if something measured is slow.

## Git
- Pushed up to: **2030da7**.
- Local, not pushed: 09ba019 (listening/follow-up voice fix), Phase 8 commit (routines).

## Known issues / notes
- Wake word model `models/hey_owen.onnx` is custom; spoken "Owen, ..." and Ctrl+Alt+O are fallbacks.
- Items 1–6 are tested with unit tests; real-laptop feedback from the user still pending.
- First start with `stt_model: auto` downloads large-v3-turbo once (~1.6 GB); falls back to small.en.
- Heavy deps not installed and need permission: pyinstaller, mss, Pillow.

## Reports
Put short reports in `docs/reports/` (e.g. `2026-12-17-install-test.md`) and link them here.
