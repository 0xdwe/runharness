# Contributing

Bug reports, fixes, clearer words and testing on other systems are all welcome.

## Before you start

- **Bugs and small fixes:** open a pull request.
- **New features, coaching rules or limits:** open an issue first, so we can agree on the behaviour before you build it.

## Rules that keep runners safe

A pull request can't be merged if it breaks one of these. [CLAUDE.md](CLAUDE.md) has the full list.

- Red flags such as chest pain or dizziness are handled in code, before any AI is asked.
- Code calculates. Totals, zones, load and limits never come from a model.
- No AI can approve a proposal or write to a calendar by itself.
- Keys stay in the system keychain, never in logs, prompts, exports or the repository.
- RunHarness never asks for, reads or stores a Claude or ChatGPT login.

## Checks

```bash
uv run pytest -q
```

Add a test when you change behaviour. For a change you can see, look at it at 390 px wide and in a full browser window, in light
and dark, using `uv run runharness --demo`. Say in the pull request what you tested, and what you only tested with the scripted AI.

**Never add real training data,** yours or anyone's. That includes FIT files, exports, screenshots and heart rates in examples.

By contributing, you agree that your work is published under [AGPL-3.0](LICENSE).
