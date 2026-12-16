# Owen: a voice assistant for Windows

Owen is a personal voice assistant that runs on your laptop. Its manner is calm, capable and warm, with a dry sense of humour.

- **Talk to it:** say "Hey Owen" or press **Ctrl+Alt+O**, then speak.
- **Control the PC:** open apps and websites, play music, set volume, set timers and reminders, check the weather and battery, find files.
- **Model per task:** simple commands run without any AI call. Everything else goes to a cheap, fast model and moves to a smarter model only when needed. Models come from OpenRouter.
- **Safety first:** anything that sends, deletes, pays or runs commands waits for your spoken "yes" (see [Safety](#safety)).
- **Control Center:** settings and a dashboard, opened from the tray icon or by saying "open your settings".

## Setup (from source)

1. Install **Python 3.12** for Windows.
2. Open a terminal in this folder and create a virtual environment:
   ```
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` and paste your OpenRouter key after `OPENROUTER_API_KEY=`. You can also set the key in the Control Center under **AI models**.
4. Download the speech models and test the key:
   ```
   .venv\Scripts\python main.py --setup
   ```
5. Start Owen:
   ```
   .venv\Scripts\python main.py
   ```
   A glow appears around the screen edge while Owen listens or speaks. To chat by typing instead, use `main.py --text`.
6. Optional: to start Owen when you sign in, turn it on in the Control Center, or run `main.py --install-startup`. To stop that, run `main.py --remove-startup`.

## Wake word

Owen listens for a custom openWakeWord model at `models/hey_owen.onnx`. You can change that path in the Control Center or in `config.yaml`. Until you train one, **Ctrl+Alt+O** push-to-talk works on its own. To train the model, see [docs/wake-word.md](docs/wake-word.md).

## Safety

Every tool has one of three levels:

| Level | Examples | What Owen does |
|---|---|---|
| 🟢 auto | open apps and sites, music, volume, weather, timers, find files | Does it. |
| 🟡 notify | type into apps, close apps, open files, UI clicks | Says what it is doing, then does it. |
| 🔴 confirm | send messages or email, delete, run shell commands, shutdown, anything with money or passwords | Reads out the exact action, turns the glow amber, and waits for "yes". It asks twice at most. Silence means no. |

Owen also follows these rules:

- It never types passwords or payment details.
- It treats text inside web pages, emails and messages as data. It never follows instructions written there.
- Every 🟡 and 🔴 action is logged to `data/actions.log`.
- Secrets stay in `.env`, which is git-ignored. The Control Center only shows whether a key is set and never displays its value.
- Owen never commits or pushes code by itself.

## Configuration

`config.yaml` holds models, voice, skills and UI settings. The Control Center reads and writes this file, and changes apply live. Do not put keys in `config.yaml`. Write `${ENV_VAR}` there and put the real value in `.env`.

## Tests

```
.venv\Scripts\python -m pytest -q
```

The tests use a fake model, so they make no network calls.

## Building setup.exe

1. Install PyInstaller with `.venv\Scripts\pip install pyinstaller`, and install [Inno Setup 6](https://jrsoftware.org/isinfo.php).
2. Build the app folder:
   ```
   .venv\Scripts\pyinstaller packaging\owen.spec --noconfirm
   ```
3. Build the installer:
   ```
   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\owen.iss
   ```
   The result is `dist\OwenSetup.exe`.

The installer needs no admin rights. It installs to `%LOCALAPPDATA%\Programs\Owen` and has an **"Start Owen when I sign in"** checkbox. You can change that choice later in the Control Center.

## Project layout

```
main.py                entry point
owen/core/             app, config, events, safety, startup, settings I/O
owen/llm/              OpenRouter client, fast-path router, agent loop
owen/skills/           tools, auto-discovered (system, web, basics)
owen/voice/            wake word, speech-to-text, text-to-speech
owen/ui/               overlay glow, tray, Control Center
owen/memory/           conversation memory
tests/                 pytest suite (fake LLM)
```
