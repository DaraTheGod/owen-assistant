# Owen — progress

Last updated: 2026-12-17 · Tests: **293 passed** · Spec: [PLAN.md](PLAN.md) (§15 = phases)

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
| 8 | Routines & learning new skills (§14c) | ⬜ todo | |
| 9 | Proactive alerts (§14d) — silent when `modes.STATE.quiet` | ⬜ todo | |
| 10 | Optional Rust upgrades (only after measuring) | ⬜ optional | |

Voice fixes between phases: 7da8326, 8bf6db8, 6d97e56, eefdbd8, 633eccc.

## The user's list (given after Phase 7)

| # | Item | Status | Commit |
|---|---|---|---|
| 1 | Hear my English better | ✅ done | ebb6b9a |
| 2 | Don't rush; wait and listen | ✅ done | ebb6b9a |
| 3 | No spoken reply for simple actions (chime instead) | ✅ done | 80529a2 |
| 4 | Smoother scrolling | ✅ done | 5cc28f6 |
| 5 | Read the screen instantly | ✅ done | eac96ef |
| 6 | Click/type/search in the right in-app search box, never Windows search | ✅ done | b12c614 |
| 8 | Multi-step actions: make a plan, do it step by step, ask when unsure | ⬜ **next** | |
| 7 | Works in the installed app (not only when run from VS Code) | ⬜ todo (with #10) | |
| 9 | "Do anything I can do on my laptop, safely, ask back when unsure" | 🟡 ongoing goal — covered by #8 plus phases 8–9 | |
| 10 | setup.exe installer (start with Windows + on/off toggle) | ⬜ todo — **needs OK to install PyInstaller**; Inno Setup also needed | |

## Next steps, in order
1. Item 8: planner — break a request into steps, show/say the plan, run each step with
   look→act→verify, stop and ask on doubt or on any 🔴 step.
2. Phase 8: routines ("good night" by voice) and record/replay a learned browser task.
3. Phase 9: proactive alerts (battery 15%, build finished, VIP Telegram), quiet in focus/gaming.
4. Items 7 + 10: package with PyInstaller + Inno Setup, test the installed build (paths, data dir, mic,
   UIA permissions, autostart toggle), fix what breaks there.
5. Phase 10 only if something measured is slow.

## Git
- Pushed up to: **c739ff3** (Phase 7).
- Local, not pushed: ebb6b9a, 80529a2, 5cc28f6, eac96ef, b12c614, plus the commit adding these tracking docs.

## Known issues / notes
- Wake word model `models/hey_owen.onnx` is custom; spoken "Owen, ..." and Ctrl+Alt+O are fallbacks.
- Items 1–6 are tested with unit tests; real-laptop feedback from the user still pending.
- Heavy deps not installed and need permission: pyinstaller, mss, Pillow.

## Reports
Put short reports in `docs/reports/` (e.g. `2026-12-17-install-test.md`) and link them here.
