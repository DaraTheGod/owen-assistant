# The lighthouse, before and after (2026-12-19)

The owner asked: "draw me a simple lighthouse with some detail and colour". At 13:10 that went badly; after the
fixes of this day it was run three more times in typed mode on the laptop (`main.py --text`, project key).

| Run | Way | AI calls | Tokens | Cost | Time | Result |
|---|---|---|---|---|---|---|
| 13:10 (installed build) | computer_task, mouse strokes on sketchpad.app, 7+ runs | ~400 | ~3.3 M | ~$0.16 | 15+ min | never clean; asked "yes" to clear its own strokes; opened PowerShell 7 times on "close the terminal" |
| 16:23 | make_design | 7 | 70 k | $0.114 | 242 s | done, but the design model hit its 9,000-token limit twice (80 s each) |
| 16:29 | + compact SVG rule, cut-off rescue | 4 | 37 k | $0.034 | 97 s | done, one design call |
| 16:31 | + design model thinks briefly | 4 | 36 k | $0.029 | 67 s | done (picture below in words) |

The last picture: red and white striped tower on dark rocks, lit lamp room with light beams, a keeper's house, sea
with waves, clouds and birds; 7.5 KB SVG, opened in Photopea as layers, checked once by the vision model.

Where the time still goes: the design model writes ~6,000 tokens (57 s) for a 7.5 KB picture, so it still thinks a
good deal even at low effort. The brain's own prompt is ~12.5 k tokens per turn (cheap on the fast model, but the
largest fixed part of every request).

Seen on the way: typed mode prints "RuntimeError: Event loop is closed" when it quits after the browser was used
(asyncio cleaning up the browser's process after the loop closed; harmless, typed mode only). Nothing was left open:
the Chrome processes that started meanwhile were the owner's own Chrome.
