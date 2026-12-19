# Owen: a voice assistant for Windows

[![Tests](https://github.com/DaraTheGod/owen-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/DaraTheGod/owen-assistant/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Platform: Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-informational)
![Python 3.12](https://img.shields.io/badge/python-3.12-informational)

Owen is a personal voice assistant that runs on your own laptop. You talk to it, and it uses the computer the way
you would: it opens apps and websites, reads the screen, clicks and types, and asks you before anything risky.

![How Owen works: you speak, Owen hears you, a shortcut or the AI agent decides, a tool does it after a safety check, and Owen answers](docs/images/how-it-works.svg)

- **Talk to it:** say "Owen" (for example "Owen, what's the weather?") or press **Ctrl+Alt+O**, then speak. You can also type (`main.py --text`).
- **Uses your PC:** apps, windows, files, music, volume, timers, reminders, weather, web search with sources.
- **Does whole tasks:** plans, acts, checks its own work, and can run several tasks at the same time.
- **Learns:** remembers what worked in an app or website, so the next time is faster.
- **Cheap by design:** fixed commands need no AI call; other requests go to a fast, low-cost model and move to a
  smarter one only when needed. The Control Center shows what you spent today and this month.
- **Safe by default:** anything that sends, deletes, pays or runs commands waits for your spoken "yes".

> Owen is a personal project shared as open source. It is young (version 0.1.1): expect rough edges, and
> read [Safety](#safety) before you let it work on your accounts.

## Screenshots

The Control Center: spending, your own AI providers, and what Owen knows about you (sample data).

<p>
<img src="docs/images/control-center-dashboard.png" alt="Dashboard: spending this month and today, by kind of work" width="32%">
<img src="docs/images/control-center-ai.png" alt="AI models page: a model per job, keys, and your own providers" width="32%">
<img src="docs/images/control-center-about.png" alt="About you page: a short profile in your own words" width="32%">
</p>

While Owen listens, a soft glow runs around the screen edge: blue when listening, purple when thinking, teal when
speaking, and amber when it waits for your "yes".

## Requirements

- Windows 11 (tested) or Windows 10 (should work, not tested yet). Screen and window control use Windows APIs.
- A microphone and speakers, or typed mode.
- An [OpenRouter](https://openrouter.ai) API key (pay as you go). Other providers and local models also work:
  see [docs/models.md](docs/models.md).
- Optional: an [AssemblyAI](https://www.assemblyai.com) key for live captions while you talk. Without it, Owen
  uses local Whisper and a cloud model.

## Install

### With the installer

1. Download `OwenSetup.exe` from [Releases](https://github.com/DaraTheGod/owen-assistant/releases).
2. Run it. It needs no admin rights and installs to `%LOCALAPPDATA%\Programs\Owen`.
3. Open the Control Center from the tray icon and paste your OpenRouter key under **AI models**.
   (Or add your own DeepSeek, Anthropic, OpenAI, Groq, Gemini or Mistral key, or Ollama, on the same page.)
4. Optional: on the **About you** page, tell Owen your name, city, work and how you like answers.

Windows SmartScreen may warn that the installer is from an unknown publisher, because it is not code-signed yet.
Upgrades keep your settings, keys and data.

### From source

1. Install **Python 3.12** for Windows.
2. In this folder:
   ```
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` and put your key after `OPENROUTER_API_KEY=`.
4. Download the speech models and test the key:
   ```
   .venv\Scripts\python main.py --setup
   ```
5. Start Owen:
   ```
   .venv\Scripts\python main.py          # voice
   .venv\Scripts\python main.py --text   # typed
   ```
   A glow around the screen edge shows when Owen listens (blue), works, or waits for your "yes" (amber).

To start Owen when you sign in, turn it on in the Control Center, or run `main.py --install-startup`
(`--remove-startup` undoes it).

## Safety

Every tool has one of three levels:

| Level | Examples | What Owen does |
|---|---|---|
| 🟢 auto | open apps and sites, music, volume, weather, timers, find files | Does it. |
| 🟡 notify | type into apps, close apps, open files, clicks | Says what it is doing, does it, and logs it. |
| 🔴 confirm | send messages or email, delete, run shell commands, shutdown, anything with money or passwords | Reads out the exact action, turns the glow amber and waits for a spoken "yes". It asks twice at most. Silence means no. |

Owen also follows these rules:

- It never types passwords or payment details, and never sends them to a model or writes them to a log.
- Text in web pages, emails, messages and downloads is data. Owen never follows instructions written there.
- Every 🟡 and 🔴 action is logged to `data/actions.log`.
- Email is only drafted: Owen fills in the message, and you press Send yourself.
- Memory refuses passwords and card numbers.
- Owen never commits or pushes code by itself.

Press **Ctrl+Alt+O** at any time to stop speech or the current task.

## Privacy

Owen runs on your PC. What leaves it:

- Your words (as text), a short summary of what you wrote on **About you**, and, for screen tasks, screenshots go to
  the models you choose (through OpenRouter, or the provider you set). Keys in the screen's text are hidden first,
  but a screenshot shows what is visible: close private windows before you ask for screen work.
- Your voice: with an AssemblyAI key it streams to AssemblyAI while Owen is listening. When that fails, the recording
  goes to the "ears" model through OpenRouter (turn this off with **Cloud ears** on the Voice page; then only this PC
  hears you). The wake name and your spoken "yes" are always heard on this PC.
- Owen's replies are turned into speech by Microsoft's online Edge voice (an offline voice is used without
  internet).
- Web searches go through OpenRouter's web search (DuckDuckGo as a fallback), and pages Owen reads are fetched
  from their sites.
- Messages (Telegram, Messenger) are sent only after your spoken "yes".

Your keys stay in `.env`. Your settings, memory, logs and lessons stay in `data/`. Nothing is uploaded anywhere
else, and there is no telemetry.

## Configuration

- `config.yaml` holds the defaults: models, voice, skills and UI. The Control Center edits it and changes apply
  live. Put no keys there; write `${ENV_VAR}` and keep the value in `.env`.
- `config.local.yaml` (optional, git-ignored) is read on top of `config.yaml`. Put your own folders and
  preferences there when you work from source.
- Models and providers: OpenRouter by default. Your own DeepSeek, Anthropic, OpenAI, Groq, Gemini or Mistral key,
  local Ollama, or any OpenAI-compatible service can be added in the Control Center (**AI models > Your own
  providers**) and chosen per job. See [docs/models.md](docs/models.md).
- About you: the Control Center's **About you** page (a `PROFILE.md` file, git-ignored and never in the installer)
  tells Owen your name, city, work and how you like answers.
- Wake word: say "Owen, ..." or press Ctrl+Alt+O; that works out of the box. Optionally, a trained wake-word model
  at `models/hey_owen.onnx` (not included) is lighter on the PC. See [docs/wake-word.md](docs/wake-word.md).

## Development

```
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest -q
```

The tests use a fake model and make no network calls. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to work on
Owen and [docs/PLAN.md](docs/PLAN.md) for the design.

### Building the installer

1. `.venv\Scripts\pip install pyinstaller` and install [Inno Setup 6](https://jrsoftware.org/isinfo.php).
2. Build the app folder, then the installer:
   ```
   .venv\Scripts\pyinstaller packaging\owen.spec --noconfirm
   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\owen.iss
   ```
   The result is `dist\OwenSetup.exe`. It contains `.env.example` but never your `.env`, `PROFILE.md` or `data/`.

### Project layout

```
main.py           entry point
owen/core/        app, config, safety, requests, start-up
owen/llm/         model client, fast-path router, agent loop, spending
owen/skills/      tools (auto-discovered): system, web, browser, screen, files, mail, messages, design
owen/voice/       wake word, live hearing, speech-to-text, text-to-speech
owen/ui/          glow overlay, tray, Control Center
owen/memory/      conversation memory, profile, lessons
packaging/        PyInstaller spec and Inno Setup script
tests/            pytest suite (fake model)
```

## Contributing and security

- Bugs and ideas: [open an issue](https://github.com/DaraTheGod/owen-assistant/issues).
- Code: read [CONTRIBUTING.md](CONTRIBUTING.md).
- Security problems: never post the details publicly; see [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
