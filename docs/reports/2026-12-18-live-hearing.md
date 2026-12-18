# Live hearing: AssemblyAI vs Whisper vs the cloud ears (2026-12-18)

Why: Owen waited 1–3.5 s after the user stopped for the cloud ears (once 6.5 s for nothing), and the caption only
appeared at pauses. A streaming speech service hears while the user talks.

## 1. The user's own voice, 5 sentences (scratchpad test `compare.py`)
Same recording to all three; "wait" = after Owen decided the user had stopped (1.2 s of quiet).

| Spoke | AssemblyAI (live) | Whisper large-v3-turbo (GPU) | Cloud ears (mimo-v2.6-flash) |
|---|---|---|---|
| 4.0 s | right, 0.0 s | right, 2.8 s | right, 1.6 s |
| 13.1 s | right, 0.0 s | "**say** about Cambodian news", 2.5 s | right, 2.6 s |
| 8.9 s | right, 0.0 s | "simple line **half**", 2.4 s | "simple line **graph**", 1.0 s |
| 19.5 s | right, 0.0 s | "at **one**", 2.6 s | "at **one**", "just **flow** it", 3.6 s |
| 23.4 s | right, 0.2 s | 1 word off, 2.6 s | **gave up** after 6.5 s |

- Wrong words: AssemblyAI 0 in 4 of 5 (the 5th: "hear/here", the same in all three); Whisper 3–9 %; cloud 0–6 %.
- First live words 0.4–1.1 s after the user began; connection 0.8 s (first one 1.4 s).
- Caveat: 5 sentences; the reference text was typed by the user after seeing the results.
- Whisper's time here is the whole recording; in Owen most of it is done during pauses.

## 2. Owen's own code against the real service (`real_live.py`, synthetic voices)
Worst case: speech starts the moment the connection is asked for, so ~0.75 s of audio waits and is sent in a burst.

| Voice | Spoke | Heard | Text ready after "stopped" |
|---|---|---|---|
| US | 3.0 s | word-perfect | 0.00 s |
| UK | 5.7 s | word-perfect | 0.00 s |
| Indian English | 8.2 s | word-perfect | 0.00 s |

Captions began 1.2–1.5 s after speech (the connection plus catching up). Billed 24 s = $0.003.

## Decision
Live hearing (AssemblyAI, model `assemblyai-stt-3-7-realtime-agent`) is the main listener. Whisper stays for the wake
word, fixed commands, "stop" and the spoken "yes"; the cloud ears hear the recording only when live hearing fails.
Price: about $0.45 per hour of talking (billed while the connection is open; one connection per request).
New accounts get $50 free (no card). AssemblyAI has no balance API, so Owen counts the billed seconds per key
(`data/live_usage.json`, key stored only as a hash) and the control center shows the estimate and a dashboard link.
