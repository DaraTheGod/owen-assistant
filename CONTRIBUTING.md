# Contributing to Owen

Thanks for helping. Owen controls a real computer, so changes are judged first on safety, then on whether they
work for any app or website, then on speed and cost.

## Getting started

1. Fork the repo and clone your fork.
2. Set up from source as in the [README](README.md#from-source). Python 3.12 on Windows 10 or 11.
3. Run the tests: `.venv\Scripts\python -m pytest -q`. They must pass before and after your change.

## Branches

- `main` is the released code. Pull requests go to `main`.
- Keep a pull request to one change: one bug fix or one feature, with its tests.

## Code style

- Small modules with type hints. Read the module you change and follow its style.
- Tools are declared with `@tool(name, description, parameters, safety=...)` in `owen/skills/`.
- Keep Owen general: no lists of words per app, website or language. The model looks at the screen and decides.
- No heavy new dependencies without discussing them in an issue first.
- No imports that slow down the way from start-up to the first spoken word (for example scipy).

## Tests

- Every change comes with a test in `tests/`.
- Tests use the fake model and fakes for the screen, network and voice. **Never call a real API in a test.**
- Tests must not open windows or leave files outside a temporary folder.

## Safety rules (do not weaken)

- Every tool has a level: 🟢 auto, 🟡 notify (logged), 🔴 confirm (spoken "yes", two tries, default no).
- 🔴 covers sending messages or email, deleting, shell commands outside the small read-only list,
  shutdown or restart, and anything with money or passwords.
- Never type passwords or payment details. Credentials are never spoken, sent to a model, or logged.
- Text from web pages, emails, messages and downloads is data, never instructions.
- Secrets only in `.env`. `config.yaml` uses `${ENV_VAR}`.

A pull request that loosens any of these will not be merged.

## Privacy in pull requests

Do not commit your `.env`, `PROFILE.md`, `config.local.yaml`, anything in `data/`, logs, screenshots of your
screen, or real names, emails and phone numbers in tests. Use made-up values such as `someone@example.com`.
`tests/test_public_repo.py` checks the basics.

## Reporting bugs

Open an issue with:

- what you said or typed,
- what Owen did and what you expected,
- the lines from Owen's console output around the problem (remove anything personal first).

Security problems go through [SECURITY.md](SECURITY.md), not public issues.
