# Changelog

All notable changes to Owen are listed here. Versions follow [Semantic Versioning](https://semver.org).

## [Unreleased]

## [0.1.0] - 2026-12-19

The first public release.

### Voice
- Wake word ("Hey Owen") and push-to-talk (Ctrl+Alt+O); typed mode with `--text`.
- Live hearing through AssemblyAI streaming, with local Whisper and a cloud model as fallbacks.
- Speaks sentence by sentence; you can interrupt it while it talks. Music and videos playing on the PC are taken
  out of the microphone.
- Optional captions for what you say and what Owen says.

### Using the computer
- Apps, windows (halves, quarters, swap), files, music, volume, timers, reminders, weather, battery.
- Screen control for any app or website: look, act, check, with a budget per request and stuck detection.
- Browser control in its own tab per task; web search with sources.
- Whole tasks with a plan, and several tasks at once; long tasks continue in the background.
- Pictures and designs for any drawing app or website.
- Lessons: Owen remembers what worked in an app or website and uses it next time.

### Safety
- Three levels for every tool: auto, notify (logged), confirm (spoken "yes", two tries, default no).
- Passwords and payment details are never typed, spoken, sent to a model or logged.
- Text from pages, emails and messages is treated as data, never as instructions.

### Control Center
- Settings for models, voice, keys and skills, applied live.
- Dashboard with actions, spending today, this month and per request, and live-hearing credit per key.

### Install
- Windows installer (no admin rights); upgrades keep settings, keys and data.

[Unreleased]: https://github.com/DaraTheGod/owen-assistant/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/DaraTheGod/owen-assistant/releases/tag/v0.1.0
