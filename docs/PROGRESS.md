# Owen — progress

Last updated: 2026-12-19 · Version 0.1.0 · Tests: **705 passed** · Spec: [PLAN.md](PLAN.md) (§15 = phases)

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
| 8 | Routines & learning new skills (§14c): `owen/skills/routines.py` (SQLite `data/routines.db`), create/list/rename/delete(🔴)/run by voice, saying a routine's name runs it, `learn_skill` records a task once and saves a recipe with parameters (replay falls back to the AI loop on a failed step), same safety levels; Control Center "Routines" page | ✅ done | 022e591 |
| 9 | Proactive alerts (§14d): `owen/skills/proactive.py` polls every 30 s, no LLM: battery low / full too long, download finished, calendar event in 10 min, VIP Telegram/Gmail (read-only from the Windows notification DB; `set_vip`/`list_vips` by voice), morning briefing once a day; jobs and reminders already announce themselves. "alert" event = toast always, spoken only when not in focus/gaming. Each trigger on/off in `config.yaml` `proactive:` and Control Center "Alerts" | ✅ done | see Git |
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
| 7 | Works in the installed app (not only when run from VS Code) | 🟡 built exe passes `Owen.exe --setup` (LLM, wake-word libs, speech model, transcript.txt); full voice run of the installed app still to be tested by the user | 241bf20 |
| 9 | "Do anything I can do on my laptop, safely, ask back when unsure" | 🟡 the operator loop (`owen/skills/_operator.py`): picture of the front window with numbered controls → `control` model picks the action → real mouse/keyboard → looks again, until the goal is done. No app names, languages or button names hardcoded. Also hover, drag, window control, menus/popups, shortcuts; clicks avoid floating widgets. Live-tested on real YouTube (search, play, full screen, speed, back, video menu), Calculator and File Explorer; Telegram and Spotify not tested yet | see Git |
| 10 | setup.exe installer (start with Windows + on/off toggle) | ✅ built: `dist\OwenSetup.exe` (~131 MB) via PyInstaller 6.22 + Inno Setup 6.7 (user install). Rebuild: `.venv\Scripts\pyinstaller packaging\owen.spec --noconfirm` then `ISCC.exe packaging\owen.iss` | see Git |

## A person to talk to (2026-12-17)
- **Knows the user:** `owen/memory/profile.py` reads `PROFILE.md` (git-ignored, never packed). A short brief goes with every request, fitting
  parts are added by meaning, `about_me` looks up the rest; tasks get it too. Re-read when the file changes; cache `data/profile.json`.
  Where: setting `assistant.profile`, else `data/profile_path.txt` (written by the installer), else next to Owen or in Documents.
- **Small talk and discussion:** persona in `agent.py`; opinions, disagreeing, honest that it is not AGI; waits 14 s instead of 8 while talking.
- **No fixed sentences:** `owen/core/phrases.py`: a new greeting at each start (model, else a list), "Yes?" in nine ways when only the name is said,
  varied confirm questions, timers, refusals. Never the same twice in a row.
- **Mouse out of the way:** `owen/skills/_mouse.py`, after every tool that clicked: random spot off buttons, links and players; not when a menu
  is open, the magnifier is on or the user moved the mouse. Live: 8 of 8 off the buttons on a page full of them.
- Not tested: the installed app with the profile, "Yes?" with the user's real voice in the room, mouse in a full-screen video.

## Many things at once (2026-12-18)
- **Background by itself:** work longer than `voice.background_after_seconds` (4 s) goes on while the user keeps talking; the result is told at
  the next quiet moment ("back to your other question"), a background 🔴 question is asked then too, "stop" ends the latest job.
  `core/request.py` (one `Request` per thing asked, own tool list), `app.py` (`_to_background`, `_has_news`, `_tell_news`). One mouse: screen jobs queue.
- **Research you can watch:** `skills/_walk.py`: Owen's own window searches (DuckDuckGo: Google blocks automated browsers), opens, scrolls, goes
  back, next site; the pages are read directly at the same time. `open_source` opens one for the user. Off: `skills.show_research: false`.
- **Spotify:** `launch()` ran `spotify:search:` links as a shell command, so the search never opened; fixed. Play is pressed once (SOUND line).
- Live (typed speech, real models): news + time + joke at once: answer after 12 s; two researches at once, no windows left; Spotify 12 s from
  closed, 5-9 s when open, right song 3 of 3. About $0.01 per research.
- Not tested: by voice in the room; two screen jobs queued; a background confirm live.

## A fast start and many ways to call him (2026-12-18)
- **Start:** first word 1.9 s after launch (was 24 s warm, 75 s at the boot of 00:08). Cause: `scipy` was imported for the first spoken word, inside
  Qt's slow import hook (12-26 s, deaf meanwhile); now numpy (`aec.resample`). Also: the greeting is prepared the time before (`data/next_hello.json`,
  `data/voice/*.mp3`), Whisper loads in the background (`SoonSTT`, the cloud ear listens until then) and from disk without asking the internet.
- **Calling:** near names ("Hey, Oban", "Omen"), the name at the end, "do you hear me", "wake up", "are you there"; a command without the name at any
  time: likely ones (`may_be_for_me`) are judged by the small model (16 of 16 right on a list), everything else stays on the laptop.
- **Soft voice:** the loudness limit goes down in a quiet room (`Mic.threshold`), never above `min_speech_rms`.
- **Room talk:** when the two ears share no word, the model is asked whether it was for Owen at all (`_nonsense`).
- Not tested: the time of a real boot; the user's voice.

## Hearing over the laptop's own sound (2026-12-18)
- `owen/voice/loopback.py`: records what Windows plays (WASAPI loopback through comtypes/pycaw, no new package), learns how it comes back into the
  microphone, subtracts it and turns down what is left. Every mic frame passes it (`Mic.cleaner`). Off: `voice.remove_own_sound: false`.
- Measured on a recording from this laptop with four-voice commands mixed in: whole sentences understood with a video at the user's loudness
  13 -> 17 of 18, half as loud 15 -> 18, more than twice as loud 9 -> 13. 13 dB less video, 1.2 ms of work per 80 ms.
- Over media the name is still needed ("Owen, next song"). Not tested: the user's own voice over loud music.

## YouTube without keys, ads all the time, and no more crashes (2026-12-18)
- **Whole page selected:** the old YouTube-app search pressed `/` and Ctrl+A without checking where the cursor was. Now `skills/_youtube.py` fills
  the search box and presses its button through the page's own parts (any language), then starts the chosen result: no keyboard, no mouse,
  no model. Live: 5 of 5 songs, the right video, about 3 s each. "Search X on YouTube" shows results (`search_youtube`); "play any song" lets the
  agent pick a real song for the user.
- **Ads:** `_ads.guard` watches the player for as long as a YouTube window is open, also in the middle of a video and for videos the user
  started; presses Skip, closes ad banners over the picture. Holds on to the player, so a look costs about nothing. Off: `skills.skip_ads`.
  The test profile got no ads in 14 videos today; the player names were proven on a real ad on 2026-12-17.
- **Crash after a click:** Owen.exe died in python312.dll at 01:03 (and 12-17 11:46), each time in the middle of writing its own crash report
  for a harmless COM error. The report now covers only the thread with the error (`config.py`).
- **Hang:** two threads reading a loading page could wait forever (1 of 2 starts). Now one reader at a time (`skills/_one_reader.py`) and
  Windows gives up after 6 s (`IUIAutomation2.TransactionTimeout`). 14 starts after the fix, none hung.

## Owen is no longer cut off by music or his own echo (2026-12-18)
- **Seen in the log:** "stopped talking: you interrupted me" 1–6 s into most replies (34 on 12-17, 13 this morning); afterwards he heard his own
  words ("Go ahead.", "I'll see you next time.") and answered them: the "cut off and repeat" the user heard. No speech errors were logged.
- **Why:** the talk-over check (`aec.BargeIn`) only knew Owen's own voice. Music or a video playing at the same time stayed in the microphone
  and looked like the user talking. A real 30 s recording with YouTube music, replayed: the old check cut **8 of 8** sentences.
- **Now:** the check subtracts what the speakers really play (the loopback: Owen + music + videos, on the same clock): **0 of 8**. A voice mixed into
  that recording is still noticed (normal loudness after 0.35 s, soft after 2 s). Without the loopback it falls back to Owen's voice.
- **And the words decide:** a loud cut now waits for the laptop's Whisper (~0.3 s): only words that are not Owen's own sentence (or "stop" / his
  name) stop him (`interrupt.someone_else`, `Listener.loud`). Before Whisper is loaded, loudness alone still counts.
- `tts.speak`: if playback fails halfway, the offline voice no longer repeats the sentence already heard.
- Tests: `tests/test_talk_over.py`.

## Apps open once, and windows go where the user says (2026-12-18)
- **Seen in the log (11:20):** "open the YouTube app" left the YouTube tab in the browser; "close the browser and open the YouTube app"
  closed Chrome by stopping every chrome.exe. The YouTube app runs inside chrome.exe, so it closed too and was opened again.
- `skills/_apps.py` knows which open window is which app: by its program, and installed web apps / Store apps by their title. A web app
  is a browser window without " - Google Chrome" at the end. "The browser" means only real browser windows.
- `open_app`: already open → put in front, never a second copy. Asking for the app of a site (YouTube, Gmail, ...) closes that site's
  browser tabs, also ones behind other tabs (the tab's own X, read through UIA). `open_website` and YouTube playing/searching use the app
  when it is installed (open or not), a browser tab only without it.
- `close_app`: closes windows like their X button (an app may still ask to save); a program is stopped only when it has no window.
  Never for the browser, whose processes also run the web apps.
- `skills/_layout.py` + tools `window` (now for a named app too: minimize, full screen, restore, close, halves, quarters, middle),
  `arrange_windows` (2 = left | right, 3 = left | two right, 4 = corners, or the places named), `swap_windows` (left <-> right or any two).
  Exact placement over the work area with the invisible border measured; apps not open are opened first. Fast-path phrases in
  `router.LAYOUT_RULES` ("put Spotify and VS Code side by side", "swap the windows", "move Chrome to the top right corner").
- Live, on windows the test opened (Paint, Notepad) and a Chrome window of its own: open twice = 1 window; left/right, swap, two corners,
  full screen, minimize, restore all as asked; a GitHub tab behind another tab closed alone; closing the browser left the YouTube app
  playing. Tests: `tests/test_windows.py`.

## Long tasks: drawing in Paint (2026-12-18)
- Run live with the real models and typed speech (`live/draw.py` in the scratchpad), one request each, Paint closed after without saving.
- **Found:** free-hand strokes never reached Paint. The mouse was only *put* at each point, and brushes ignore that: a zigzag became one
  straight line and a circle a dot. `_input.drag_path` now sends real mouse moves; drags (sliders, shapes) use it too.
- **New action** `draw` (hold the button through up to 80 points: curves, smiles, letters) and `hold` (shift / ctrl / alt) for `drag`
  (round circles, straight lines). Operator rounds 25 -> 40; when the rounds run out it says "couldn't finish yet" and the task harness goes on.
- **Drawing rules** in the operator prompt, general for drawing apps: plan where parts meet, one part per round and look, set a new shape
  down before picking another colour (it recolours the selected one), colour areas with fill or filled shapes instead of hatching,
  commit text by clicking outside.
- Results: house 1 (before) walls red and roof wrong; house 2 right (black walls, red roof on top, brown door, sun in the corner; one stray
  line) in 151 s, $0.02; smiley in 297 s, $0.05 (blocky right eye); tree 1 hatched with thin lines; tree 2 (after the fill rule) solid
  green crown, brown trunk, "Spring" in big letters, 217 s, $0.04. The task harness took over each time the operator ran out of rounds.

## Long tasks of other kinds (2026-12-18)
Live, real models, typed speech (`live/task.py` in the scratchpad). Windows and files the tests made were removed after.
| Task | Result | Time | Cost |
|---|---|---|---|
| Web research -> three sleep tips written in a new Notepad note | right; 1st run saved a file to the Desktop, 2nd to Documents unasked; 3rd (after the fix) typed into a new unsaved tab | 39-54 s | $0.01 |
| Folder on the Desktop + plan.txt with a pasta shopping list + open the folder | right; `open_file` first missed "Desktop\..." | 13 s | $0.001 |
| Calculator and Notepad side by side, 15 % of 2480, answer into Notepad | 372 right, but messy: dragged one of the user's Notepad tabs out to a new window, moved windows by hand | 63 s | $0.01 |
| Settings: Windows version, RAM, free space on C | all three right | 19 s | $0.002 |
Fixed from these:
- **Keys never go to a model:** a Notepad tab was named after an API key and was sent with the screen. `safety.KEY_LIKE` / `hide_keys`
  (sk-, ghp_, AKIA, xox, AIza, JWTs, private-key blocks, long mixed random strings) now cleans control names, values, titles, page
  text (`_reader.tidy`) and element lists (`screen.visible_elements`); the operator's picture gets a black box over such controls.
- **No files nobody asked for:** worker and operator rules, and `write_file` says it is only for files the owner asked for.
- `open_file` understands "Desktop\X" like the file tools. The operator places windows itself (`window` left/right/corners) and is
  told never to drag a title bar or tab. Task cleanup only looks at app windows (it was "closing" 15 popups of Notepad).

## Every install replaces the old one (2026-12-18)
- `packaging/owen.iss`: fixed `AppId=Owen` (the same as before), `PrepareToInstall` stops every running Owen first (`Owen.exe`, and a
  project-folder copy via `packaging/stop_owen.ps1`: python running a main.py next to owen\core\app.py), `[InstallDelete]` removes the old
  program files (`_internal`, `Owen.exe`) and the old "Jarvis" start-up/desktop shortcuts. config.yaml, .env and data\ stay.
- Built and installed (silent) on the laptop: new exe, a planted leftover file gone, Jarvis.lnk gone, Owen.lnk kept, config/.env/25 data
  files kept. Installed Owen started, greeted in 1 s, Whisper on the GPU, no errors. Installer 158 MB, 0 private files.

## A task closes the tabs it opened (2026-12-18)
- `_apps.browser_tabs()` (UIA tab items, keyed by window + runtime id) and `_apps.close_tab(key)` (the tab's own X).
- `_worker.py`: before an opening step it notes the tabs in browser windows that were already open; new ones after it are the task's
  (waits up to 2 s for web tools). At finish they are closed unless listed in `keep`; tabs in a window the task opened close with the window.
  The step result tells the model which tabs it opened. Rule 9 now says windows *and* tabs; "save work before you finish" is gone.
- Live, in my own Chrome window: the new tab was found and closed, the first tab stayed, the YouTube app was untouched. 550 tests pass.

## Word editing, live (2026-12-18)
- First run: 221 s, $0.045, typos ("Slep", "mod"). Word's page calls itself read-only, so `type_text` refused and the model
  typed with key chords (`s+l+e+e+p` loses the second e). It also opened Microsoft To Do: "Microsoft Word" fuzzy-matched it.
- Fixes: a read-only document with a text cursor in its window counts as editable (`_input.has_caret`); `press_keys` refuses
  chords with two or more letters and points to `type_text`; `best_match` tries the name without its first word ("Word") and
  only accepts a fuzzy match when every word said is in the name. Model errors now log the provider's reason.
- Second run: 36 s, $0.003, clean document (bold centered title, three bullets), left unsaved for review; closed after with Don't save.

## Photopea poster, live; browser sandbox; tests kept off real windows (2026-12-18)
- Poster ("dark blue, 'Owen Test' in big white letters, don't save"): first run 249 s, $0.039, not done (clicked the
  'Advertisement' panel 5 times, text layer invisible, then asked about a 'Delete' and the test said no). Prompt: close an ad
  only with its own X, never click the ad; text = size and colour first, set it down, check it shows. Second run: 57 s,
  $0.008, right (checked on the picture).
- Owen's browser ran with `--no-sandbox` (Playwright's default): now `chromium_sandbox=True`; checked it starts and loads pages.
- A test (`search_in_app`) used the real window in front; it was the user's YouTube tab, and it searched "Cambodia" there.
  Undone with the tab's Back button. Now `tests/conftest.py` patches `_input.target_window/foreground/focus_window/_send`
  for every test, so no test can reach a real window or send real keys.
- Zoom and "stuck, then look up how" not run live: the user was at the laptop; zoom has unit tests.

## Owen no longer goes deaf when the graphics card is full (2026-12-18)
- Installed log, 13:16: "voice loop crashed" - `RuntimeError: CUDA failed with error out of memory` in Whisper while it
  listened for its name over music. After that only the ad skipper ran until a restart.
- `stt.STT._hear`: on a CUDA/out-of-memory error it goes on with the CPU model and tries the GPU again after 10 min.
  `app.run_voice`: an error while waiting to be called is logged and listening starts again (gives up after 8 in 10 min).

## Neobrutalism poster in Photopea, live (2026-12-18)
- The plan understood the style (cream/bright flat colours, thick black borders, hard offset shadows, bold type).
- Run 1 stopped at once: Enter after typing a colour code (FFF6E5) was treated as sending a message. Now a typed text
  counts as a draft only if it could be a message: a bare value (hex colour with a digit/#/capitals, number + unit) can't.
- Run 2: 368 s, $0.059, weak: yellow background, white OWEN/COFFEE with drop shadows, a stray black square, no thick
  borders. The operator got "stuck" 6 times (each a fresh computer_task), pressed ctrl+j (Chrome opened Download history,
  then 30 clicks were labelled with it), and asked to delete a layer (the test says no). Nothing was downloaded.
- The cheap control model is not precise enough for a real design by clicking alone.
- User chose "build from code": new tool `make_design` (`owen/skills/design.py`). The smart model (route `design` =
  smart, 9000 tokens) writes the design as an SVG; it is cleaned (no scripts, events, outside links, DOCTYPE/ENTITY),
  font names turned into the full names Photopea knows (Poppins 800 -> Poppins-ExtraBold), kept in `data/designs/`, and
  opened in Photopea in Owen's browser via its `#{"files": [...]}` address (a running Photopea gets it as a script
  message instead; with no Photopea open its old saved session is cleared so it can't cover the new design). Then the
  vision model checks a screenshot like an art director and one fix round follows if needed. `change` revises the last one.
- Run 3 (design tool, before fixes): right design hidden behind a restored old document. Run 4: a real neobrutalism poster
  (cream, thick black frame, hard offset shadows, flat yellow/pink/blue blocks, Anton type, a cup, named layer groups),
  98 s, $0.036, check said OK.

## Helpers: one task, many parts at the same time (2026-12-18)
- User: prefer fast ways over the mouse (APIs, code, MCP), real parallel work like sub-agents, not a queue; any task, any site.
- Only screen work is one at a time (one mouse: `_operator._lock`); requests already ran side by side.
- `work_in_parallel` (worker tool, main task only): up to 6 parts, each a full Worker (plan, tools, check) run at the same
  time. Before each start the free memory is read (`free_gb`, GlobalMemoryStatusEx): a helper starts when 0.8 GB is free
  beyond a 1.5 GB reserve, or when none is running; starts are 3 s apart so the reading includes the last one's pages.
  A helper closes its browser tab as soon as it is done; it never writes files or opens apps for show (it returns facts);
  the main task tidies what helpers opened. Helpers don't hire helpers and don't speak.
- Owen's browser: a tab per task (`browser.OWNER` ContextVar), so parallel jobs never share a page.
- Worker prompt: fastest way first - direct tool, then Owen's own browser tools, computer_task only for real screen work;
  independent parts go to work_in_parallel. do_task: several goals in one request run at once.
- Live 1 (before the memory/helper fixes) was cut off when the laptop ran low on memory (Claude Code was killed). Its
  helpers had written 2 note files (moved to the Recycle Bin) and left 3 tabs in the user's Chrome (closed).
- Live 2: "compare starting prices of the newest iPhone, Galaxy S and Pixel from the makers' sites, in a Notepad note":
  3 helpers in Owen's browser, done in 88 s; whole task 127 s, $0.027; no files; one unsaved note (closed after with
  Don't save; the user's 16 restored Notepad tabs untouched).

## Recorded demo, 16:55 (2026-12-18): what the log showed
- Request: "open YouTube and play my favorite song, then … Cambodian news, summarize it (… draw a line house)".
- Hearing: the cloud ears timed out (3 s limit) on 15 of 77 sentences today, all long ones, so Whisper's text was used
  ("Cambodian U"). Recording started 16:54:50 and ended about 21 s later: the 20 s cap most likely cut off "draw a
  line house"; it came as a separate sentence at 16:56:31 and was drawn in 27 s. The mic level was low all day.
- Done (this commit): longest request 20 -> 60 s; wait after a finished-sounding sentence 0.8 -> 1.2 s; the cloud ears
  wait 3 s + 0.15 s per second of speech (max 10 s); clips up to 70 s go to the cloud. The installed config.yaml was
  updated too (the installer keeps it).
- Still to do, in order:
  1. ~~Lower music while Owen speaks~~ done: `voice/duck.py` lowers every app that is playing (not Owen) to 20 % of
     its own volume in Windows' per-app mixer while Owen talks, and puts it back 0.7 s after his last reply (not if
     the user changed that volume meanwhile). One COM thread of its own; `data/ducked.json` restores sound left low by
     an Owen that stopped mid-sentence. Config `duck_media`, `duck_level`. Checked on the real mixer: 1.0 -> 0.2 -> 1.0.
  2. ~~Favorite song~~ done (brief): "my favorite/usual X" comes from profile or memory; unknown -> ask one short
     question, then do it and remember it; never pick for them.
  3. ~~YouTube app~~ done: `_youtube.search` counted only a window title with the search words as success; the app keeps
     "YouTube" as its title, so a working search looked failed and the song went to Chrome. Now new results on the
     page count too, the app gets a second longer try, and leaving it for Chrome is said. `start` takes the result's
     name when the app's title doesn't change (no 8 s wait). `_ads.video_window`: with several YouTube windows, the one
     showing an ad.
  4. ~~"Summarize it again"~~ done (brief): "again / repeat / summarize it again" = say it again, no tool.
  5. ~~Several jobs~~ done: the brief asks for a few words naming the jobs alongside the tool calls; the agent speaks
     them while the jobs run (main conversation only: `Agent.names_jobs`, off for helpers and routines).
  6. ~~Log the time of each step~~ done: `core/timing.py`, one `timing:` line per spoken request in owen.log
     (wait, laptop text, cloud ears, brain, voice = total after you stopped). Steps done during the pause count 0 s.
- Measured (synthetic speech, real cloud ears, 2026-12-18): whole recording 3 s -> 2.0 s, 20 s -> 1.3 s, 44 s -> 2.3 s;
  streaming (only the last 4.7 s piece left, earlier pieces' text as context) -> 0.8 s, text joined correctly.
  Whisper was not measured: the GPU (RTX 3050, 4 GB) had 2.2 GB free with the installed Owen on it.
- Found: at each pause `_whole_command` re-transcribed the WHOLE recording and sent the whole recording to the cloud
  ears again, so long requests got slower.
- Streaming (done): `voice/pieces.py`. At each pause only the audio after the last cut is written down
  (`STT.transcribe_after`, earlier pieces as Whisper's prompt) and sent to the cloud ears in the background with
  "Earlier in this same request the user said: …". When the user stops, only the last piece is left; `Pieces.better`
  joins the cloud's pieces (the laptop's text where the cloud missed one). Fixed commands skip the cloud as before.
  Live words: `StateBus.words` -> the glow window draws subtitles at the bottom (last ~3 lines) while listening and
  thinking; the cleaned-up text replaces them when Owen starts working.

## Live hearing (2026-12-18)
- Why: after the user stopped, Owen waited 1–3.5 s for the cloud ears, and captions came only at pauses.
- Tested on the user's voice (docs/reports/2026-12-18-live-hearing.md): AssemblyAI streaming had the text ready when
  the user stopped (0.0–0.2 s) and got 4 of 5 sentences fully right; Whisper 0, cloud ears 1 (and once gave up).
- Done: `voice/live.py` — one websocket per request (`Live`): every mic frame goes to the service while recording
  (`Tap` in `_record`), words come back and are the caption (`bus.words`), `settle()` = ForceEndpoint + the finished
  text, closed right after the request (billing stops). Whisper keeps the wake word, fixed commands, "stop" and the
  spoken "yes" (confirm questions never use the live text). The cloud ears now run only when live hearing fails.
  Timing line step "cloud ears" is now "hearing".
- Credit: `voice/live_usage.py` counts the billed seconds per key (hash only) in `data/live_usage.json`; the control
  center (AI models → Keys) has the AssemblyAI key field, Owen's estimate of what is left of the $50 free credit,
  and a dashboard button. A refused key (out of credit / not accepted) is said once and skipped for an hour; a new key
  starts a new count. Voice page: `live_ears`, `cloud_ears` switches.
- Live check with Owen's code (synthetic voices, real service): word-perfect, text ready 0.00 s after "stopped",
  even when speech starts before the connection is open (0.75 s).
- Installed build: the key must be pasted once in the Control Center (the installed .env is separate).
- Captions for both sides: Owen's sentence is shown while he says it (`TTS.on_sentence` -> `StateBus.said` -> the
  glow window, tinted like his glow; the user's words stay white). Switches in General: `ui.captions_you`,
  `ui.captions_owen`, read live. The control center now shows a setting's default when an older installed
  config.yaml lacks it, and saving adds the missing line (`settings_io.add_yaml_scalar`) instead of failing.

## Keys and settings, from the user's log (2026-12-19)
- OpenRouter answered "401 API key expired" for every model: the user needs a new key (Control Center → AI models →
  Keys → Set). The same key was also set as a Windows user variable, and `load_dotenv` didn't override it, so a key
  replaced in the Control Center would have come back as the expired one at the next start. Now `.env` wins
  (`load_dotenv(override=True)`).
- "Couldn't save: 'llm.routes.control'": the installed config.yaml has no such line; adding a missing setting now
  works at any depth (`settings_io.add_yaml_scalar`), and an empty box is no longer saved as a change.
- Found, not fixed yet: with no wake model (`models/hey_owen.onnx` doesn't exist), "Owen, do X" said in one breath
  goes through `_spoken_wake` (Whisper + cloud ears, 8 s cap), so live hearing only hears the follow-ups in a
  conversation (`listen`). Only 1 live session was billed overnight.

## Think first, right tool (2026-12-19, from the lighthouse log)
- The log: "draw a simple lighthouse" went to computer_task, which drew stroke by stroke with the mouse (391 screen
  looks, 3.3 M of the day's 4.2 M tokens, 7 tries, undo after undo, never clean). "Close the terminal" opened PowerShell
  again and again: "terminal" only matched `wt`, so no window was found and the operator went looking.
- Done (item 1 of the plan): the brain's rules say think first and pick the surest, fastest way; pictures go to
  make_design (its prompt now draws PICTURES as finished illustrations - subject, background, light and shade - besides
  designs; its check judges proportions and stray marks); computer_task refuses drawing goals in code and points to
  make_design (unless the user names Paint). Closing: every console counts as "the terminal"; with no console window,
  close_app never stops console processes (VS Code's terminal, Owen's own commands); the operator refuses to open an
  app the goal asks to close (`_operator.closing`).
- Done (item 2, 1f520fc): clearing or deleting in a window or tab Owen opened for this request needs no "yes"
  (`Request.windows` / `Request.made`, filled by the operator's opens and the worker). The user's tabs, windows they had
  open, Explorer files, and sends/buys/posts still ask.
- Done (item 3): 60 screen looks per request over every run (`_operator.REQUEST_LOOKS`); the operator warns, then
  stops "stuck", when the same screen keeps coming back or after undo upon undo; strokes on a canvas no longer count as
  "nothing changed"; the task worker stops using the screen after two stuck runs and takes another way.
- Done (item 4): each screen look was ~7.4k tokens (median of 612 looks), growing to 20k in long runs. The action
  list is 2.3k -> 1.7k tokens (each description once; effect explained in the rules), the rules 1.3k -> 0.9k (drawing
  and music/video rules only when the goal needs them), at most 100 controls (was 130), and past 10 rounds the older
  ones fold into one note (what was done + page text read), so a long run stops growing.
- Done (item 5): Owen learns from its own work. `memory/lessons.py` keeps short lessons per app or site
  (`data/lessons.json`, git-ignored, kept by the installer): how it works, what failed, what worked; learned again =
  surer, newest experience wins, least sure forgotten first, secrets refused. After a screen run or a task that got
  stuck, failed or took 8+ steps, one cheap fast-model reflection writes 0-3 lessons, in the background. The worker's
  facts and the operator's rules get the lessons for the apps/sites named in the goal or in front (as information).
  Control Center > Memory lists them, with "Forget this lesson".
- Done (item 6): the double reply at 13:16 was the cloud ears writing down the owner's sentence from its situation
  (the last few sentences) while the laptop heard room talk. `ears.copied` drops such a hearing. The same request said
  again while it is still running in the background gets a fixed "I'm already on that one" (no brain call, not started
  twice; short commands like "next song" still repeat). A background question that comes after the owner moved on is not
  asked (it stays in the notification).
- Done (item 7): Dashboard shows today and this month: cost, tokens, calls, and tokens by kind of work (screen, talk,
  tasks, hearing...), from `llm/usage.py`. Every request (voice and typed) counts its own calls and logs one line when it
  ends: "request cost: N AI calls, T tokens, $C, S s, L screen looks - <request>".
- Live test (docs/reports/2026-12-19-lighthouse.md): the same lighthouse now takes 4 AI calls, 36 k tokens, $0.029,
  67 s (was ~400 calls, 3.3 M tokens, never clean). Fixes found on the way: the design model ran out of room twice
  (it thought ~5 k tokens first): the SVG must stay compact, a cut-off reply keeps its complete part, and the design
  route thinks only briefly (`THINK_LESS`).
- For any task, not just the lighthouse: also live-tested a cat on a sofa (76 s, $0.031), a coffee-sale poster (73 s,
  $0.030), "open Calculator and work out 245 times 18" (12 s, 3 screen looks, $0.0013; Owen then learned by itself
  that typing is faster than clicking) and a web question (8 s, with its source). Prompt examples no longer lean on
  lighthouse parts.
- For any app or website, not just Photopea: make_design takes `open_in`. Installed apps get the picture opened in
  them (vector editors the SVG, others a PNG made with Qt); Store apps without a command are opened and the screen
  opens the file; a website or web app (Canva, Figma...) gets the files and the steps to upload them. The check looks at
  the picture itself, so it works for every app. "Draw X in Paint" = made at once, opened in Paint (live: 46 s,
  $0.022); the mouse draws only when the owner asks for drawing by hand.
- Installed build: 0.1.1 (18:51), running. Its log showed mic peak 0.000 before and after the update (mic muted or another input?).
- Known: one test (`test_a_background_job_asks_before_it_sends_and_default_is_no`) timed out once while the laptop was
  busy (suite took 172 s instead of 50 s); it passes on its own and in the next full run.

## Open source, v0.1.0 (2026-12-19)
- Files: `LICENSE` (MIT), `README.md` (rewritten for everyone: install, safety, privacy, build), `CONTRIBUTING.md`,
  `SECURITY.md` (ask for a private contact, no details in issues), `CHANGELOG.md`, `.github/` (tests on windows-latest for every push
  and pull request, issue and PR templates). `owen.__version__ = "0.1.0"`, on the About page and in the installer
  (`AppVersion`, `LicenseFile`; LICENSE is installed).
- Private stays private: `config.local.yaml` (git-ignored) is read on top of `config.yaml`. In a git checkout the
  Control Center saves there (`config.settings_file`), so the public `config.yaml` stays general; the installed Owen
  keeps its own `config.yaml`, `.env` and `data\`. The owner's folders moved there. `.env`, `PROFILE.md`, `data/`
  stay ignored; `tests/test_public_repo.py` fails if they are tracked or personal values reach `config.yaml`.
- Removed a pasted chat wrapper from the top and end of `PLAN.md`. History scan (77 commits): no keys, `.env`,
  profile or data ever committed; author email is the GitHub noreply.
- 0.1.1: Control Center "Your own providers" (`owen/llm/providers.py`: presets, `save` into config.yaml via
  `settings_io.put_yaml_section` or into config.local.yaml, free "Test" = GET /models, http only for this PC) and
  "Use this model" per job, no restart; model names with an unknown provider are refused on Save. "About you" page
  writes the profile file (owen.profile.path, else data/PROFILE.md), refuses real secret values. Tests:
  `test_providers.py`, `test_control_center.py` (off-screen window, fake Owen, temp files).
- README pictures in `docs/images/` (Control Center rendered off-screen with sample data only, `how-it-works.svg`);
  the explainer page "How Owen works" (claude.ai artifact) covers architecture, flow and workflow.
- `docs/models.md`: how to use other providers (DeepSeek, Anthropic, OpenAI, Groq, Ollama) per job, and what needs OpenRouter.
- v0.1.0 tagged; the owner makes the GitHub release with `OwenSetup.exe` (built and installed 18:02). The owner skips the
  GitHub description and private reporting settings. The first Actions run passed on windows-latest.

## Next steps, in order
0. Agent work (2026-12-17), still open:
   - Not run live yet: zoom, "stuck on screen, then the agent looks up how"; everything by the user's own voice.
     Close every window after each live test: the laptop has little free memory.
   - MCP servers as extra tools: small stdio client (no new package), read-only tools free, the rest asks first. Ask the user which.
   - Music/video understanding and live screen text: ask the user first (cost, privacy).
1. User tries real tasks in the installed build; fix from `data/owen.log` (lines starting `operator:`).
2. Phase 10 only if something measured is slow.

## Git
- Pushed up to: tag **v0.1.1** (2026-12-19). Releases: v0.1.0 and v0.1.1 are made by the owner on GitHub with `dist\OwenSetup.exe`.

## Known issues / notes
- 2026-12-18 18:21: the laptop hard-reset (Kernel-Power 41, bugcheck 0, no power button, on AC, ~7 GB free) during
  the second full build in a few minutes. The reset zeroed `.git/refs/heads/main`; the commits were intact (reflog),
  the ref was pointed back at 124e363 and `git fsck` is clean. Builds now run on 2 cores at below-normal priority
  (ProcessorAffinity 3); cause unknown (heat or power under long full load is the guess).
- Music and videos: `voice/over_media.py` looks for the name every 0.7 s while a player is on (local Whisper with "Owen" as hint),
  `skills/_player.py` asks Windows who is playing (winrt, 1 MB), pauses exactly that and resumes it afterwards, unless the user decided
  about the sound. `voice.pause_media: false` turns it off. Measured with 4 simulated accents over a talking video: name heard 19/20
  (video quieter than the voice), 16/20 (about as loud), 14/20 (louder, but then the command itself is mostly misheard); it takes about 1 s; 1-2 false pauses per minute on a trick text ("owing money"). Real YouTube player: pause and resume
  work. Games and apps without media controls are not paused. Not tested: the user's voice in the room. Ctrl+Alt+O pauses at once.
  Better still, later: subtract the laptop's own sound from the mic (needs loopback recording; the echo canceller is there).
- Hearing: "find some news" was changed to "find something new" by the cloud ears, because it fitted the screen. When the laptop's and the
  cloud's version differ in a word that matters, the brain now gets both (`Agent.also_heard`). Live: gives the news.
- After a task Owen closes the windows it opened, except what the user asked to see or hear (`finish.keep`). Live: Calculator closed,
  Spotify kept playing.
- Said bit by bit, live: budget made (5 s), "also add internet, 20" (13 s), "no wait, rent is 220" (8 s): same file updated and checked.
  Owen may update files it made itself while it is running; other files need a yes. It reads .xlsx and .pptx too.
- The agent (`do_task`: `planner.py` + `_worker.py`, replaces `plan_task`): reads the facts first (open windows, installed apps, folders),
  writes a plan with one checkable end result, uses all tools, adapts, looks up how when stuck, has its result checked by a second model
  call (with a picture if the screen was used), closes windows it opened itself, ends on a "no", and keeps the task for 30 minutes so an
  answer, an addition or a change continues it. Live: web research, Word file, opened (33 s, ~1 cent); 11 messy files sorted and verified
  (20 s); missing folder: searched, then asked; Calculator and Notepad (31 s).
- `files.py`: read/write (.docx, .xlsx with formulas, .txt, .csv, .md, .html), folders, copy, move; replacing and deleting ask first.
  System folders, programs/scripts and key files are closed. `find_app`/`open_app` never type into Windows search any more.
- A window showing a file with keys is never photographed or read.
- Speed (measured live): "what do you see" ~10 s -> ~3.4 s, research 46 s -> ~12 s on a slow site. How: shorter pause before answering
  (0.8 s), cloud hearing starts during the pause, Muse thinks `minimal`, a finished tool answer is spoken as it is (`last_step`),
  one slow web page or model call can no longer hold everything up (whole-call time limits).
- Stop / interrupting: `owen/voice/interrupt.py` listens for "stop" or "Owen" while he talks or works. Tested with simulated voices over
  the real speakers (0.4-1.6 s, no false stops). Not yet tested: the user's own voice.
- YouTube ads: `owen/skills/_ads.py` sees an ad from the player's own state (any language, no model, no mouse), waits and presses Skip.
  Starts by itself after Owen plays a video; screen control waits for the ad before touching the player; "skip the ad", and "skip"/"next"
  during an ad. One full skip on a real ad so far (YouTube rarely shows them to the test profile). Ads without a button play out.
- 2026-12-17, from the user's real log: (1) the installed Owen was still the 09:05 build, so none of the later fixes were in use; (2) a question from Owen ("tell me which video...") was only a beep: replies over 10 words or with a question are now always spoken; (3) `llm.max_tokens: 400` cut answers off or left them empty, and empty was reported as "Done.": now 2000 (old configs are moved forward), an empty answer is retried once, then admitted.
- Conversation: Owen does every part of a request, asks first when it is vague, offers one specific next step after reading/finding, and "something else" excludes what he already gave. Live-tested as typed conversations (`research`, `ask_document` real; laptop actions stubbed), not by voice.
- Reading (2026-12-17): `_reader.py` takes the whole text of the page/document in front through UI Automation (not a screenshot); passwords and keys are hidden. The operator has `read_page` and goes on over next pages/links. `summarize_document` with no source used to read only Owen's own browser or 40 visible names. Live: 65,201-character article in 1 s, summary in 3 s; two articles read and compared in 11-24 s.
- Web search: DuckDuckGo now answers with a robot check, so `look_up` had stopped working. Search goes through OpenRouter's web plugin (parallel engine, ~$0.001 per search); DuckDuckGo is only the fallback. New `research` tool: 4 searches, up to 8 pages read, one summary (~10 s, about 1 cent).
- Not tested for reading: Word, PDF viewer, Telegram. Apps that expose no text fall back to the picture plus scrolling. Text over 200,000 characters is cut.
- Coding tools: `_win.find_program` finds VS Code and Claude Code when they are not on PATH; `coding.project_dirs` = the owner's own folders (in the git-ignored `config.local.yaml` and the installed config). `project_info` (read-only) gives the project's real commands so the model doesn't guess. Cancel stops the whole process tree. Live-tested: opening a folder in VS Code, a real Claude Code fix on a throwaway repo, then its tests. When a command turns out to be a web server, `_servers.py` notices its page, opens it and says so. The coding agent edits files but can't run commands.
- 2026-12-17: the NEXUS Island widget (always on top, top centre) lay over YouTube's search box and took Owen's clicks. Every operator click now checks which window would receive it (`_input.clear_point`), uses an uncovered spot of the control, or focuses/presses the control directly.
- Operator, live: renaming a file in File Explorer works and no longer asks for a "yes" (Enter after typed text still asks in every other app). "Go back" on YouTube worked but took 17 s.
- Talking over Owen (`owen/voice/aec.py`): echo canceller + detector. Tested with simulated voices and the laptop's real echo; needs the user's own voice. `voice.barge_in: false` turns it off. Confirm questions can't be interrupted; their yes/no uses local Whisper only.
- Accepted commands, and for 90 s after talking other sentences, are sent as audio to the ears model (`voice.cloud_ears: false` = laptop only).
- Over the monthly budget, screen control and cloud ears stop; the cheap brain keeps answering.
- 2026-12-17 bug: in the YouTube app window `search_in_app` picked Chrome's hidden address bar, pressed Ctrl+A on the page and reported success. The word-list/shortcut search was deleted; `search_in_app` and `computer_task` now use the operator loop.
- Models (measured 2026-12-17, see docs/reports/2026-12-17-models.md): brain, vision and screen control = meta/muse-ember-1.1; ears = xiaomi/mimo-v2.6-flash (fallback qwen3.8-omni-flash, then local Whisper). `config.py: NEW_DEFAULTS` moves old defaults in an installed config.yaml forward.
- For 90 s after a conversation, an overheard sentence without "Owen" goes to the small model as text to decide if it was meant for Owen (`voice.smart_follow_up: false` turns it off).
- Wake word model `models/hey_owen.onnx` is custom; spoken "Owen, ..." and Ctrl+Alt+O are fallbacks.
- Items 1–6 are tested with unit tests; real-laptop feedback from the user still pending.
- First start with `stt_model: auto` downloads large-v3-turbo once (~1.6 GB); falls back to small.en.
- Installed with permission: pyinstaller (venv), Inno Setup 6 (user, %LOCALAPPDATA%\Programs). Still need permission: mss, Pillow.

## Reports
Put short reports in `docs/reports/` (e.g. `2026-12-17-install-test.md`) and link them here.
- `docs/reports/2026-12-18-live-hearing.md` — AssemblyAI vs Whisper vs cloud ears on the user's voice.
