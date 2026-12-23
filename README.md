# RunHarness

**Your own running coach, on your own computer, with the AI you choose.**

Say what you want from running, in your own words: a first 5K, a faster marathon, or just staying fit. Answer a few questions and
get a plan that starts from what you really run, with the reason for it. After each run, type one messy sentence. You get an
honest debrief, a saved log, and a next session that changes if it needs to.

[Get started](#get-started) · [How it works](#how-it-works) · [Your data](#your-data-stays-yours) · [Contributing](CONTRIBUTING.md) · [Issues](https://github.com/0xdwe/runharness/issues)

![Today in a browser window: the next session, a one-tap effort rating, and rings for the week, recovery and sleep](docs/images/today.jpg)

## Get started

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs everything else, including Python.

**Try the demo first.** It uses an invented runner, needs no accounts and keeps nothing:

```bash
uvx --from git+https://github.com/0xdwe/runharness runharness --demo
```

Add `new` at the end to see the first day instead: an empty app that asks what you want.

**Then set up your own:**

```bash
git clone https://github.com/0xdwe/runharness.git
```

```bash
cd runharness
```

```bash
uv run runharness
```

Your browser opens at `http://localhost:8765`, and after a short welcome you go through three steps:

1. **Choose your AI.**
   - Claude Code or Codex, if you already use one. RunHarness runs the app you're signed in to and never sees your login.
   - An Anthropic or OpenAI API key.
   - Any OpenAI-compatible server, including a local model.
2. **Connect Intervals.icu** (free, optional). It brings in runs from Garmin, COROS, Polar, Suunto and others. It can also
   pass approved workouts on to Garmin watches, and to COROS with mixed reports. Other brands vary. Your key is on Intervals.icu under Settings, Developer.
3. **Say what you want.** Start running, a race from 5K to the marathon, general fitness, maintenance, or a comeback. You see the whole
   plan, with its reasons and two dials for volume and difficulty, before you start it.

To update later, run `git pull` in the folder and start it again. Your data isn't in that folder, so updating can't touch it.

## How it works

The AI is the voice. RunHarness is the coach's notebook, calculator and rule book.

- **Code does the maths.** Totals, zones, load and limits never come from the model.
- **Safety doesn't depend on the AI.** Chest pain, fainting or dizziness stops training in code, before any AI is asked. Sharp
  pain, or the same pain three runs in a row, leads to rest days, and code decides that too.
- **It warns, and you decide.** If a goal, a week or a workout looks risky, you hear what could go wrong and what it would do instead.
  Then you can do it anyway. Pain and medical stops are fixed, so are easy days after several warning signs, and someone new to
  running does a first 5K before a longer race.
- **Already in training?** Your last four weeks come from Intervals.icu, or you type them, and the plan carries on from there.
- **Easy to change.** Set your weekly distance, longest run or any workout by tapping, or say "make next week 45 km" in the chat.
- **Life happens.** Missed runs, a holiday, new days or a new goal rebuild the plan from what you really ran. Lost km are never added back.
- **You approve big changes.** You see before and after, then approve or reject. No AI can approve its own idea.
- **Switch AI any time.** Your history, plan and limits stay the same.

![A new plan before you accept it: the goal, the reasons, and the distance week by week](docs/images/preview.jpg)

![Plan in a browser window: all seven days with their sessions](docs/images/plan.jpg)

| A debrief on a phone | Trends, in words first |
|---|---|
| ![A debrief that starts with the verdict](docs/images/debrief-phone.jpg) | ![Trends on one page: each metric is a row with a plain verdict, and its chart opens in place](docs/images/trends-phone.jpg) |

## Your data stays yours

- **On your computer.** Runs, chats and plans are in one database file in `~/.runharness`. Keys go in your system's keychain.
- **No RunHarness account, server, tracking or fee.** You pay only for the AI you choose.
- **What leaves your computer:** the facts a debrief needs go to your AI, and workouts you approve go to your Intervals.icu
  calendar once you allow it. With a local model, the coaching stays on your computer too.
- **Take it with you.** Settings, Export gives you everything in one JSON file.

## More ways to use it

| What | How |
|---|---|
| On your phone, on the same Wi-Fi | `uv run runharness --phone`, then Settings, Use it on your phone |
| From inside Claude Code | `claude mcp add runharness -- uv run --directory /path/to/runharness runharness mcp` |
| Without Intervals.icu | Log, Add a run from a file (FIT, TCX, GPX or CSV) |
| Sleep, HRV and resting heart rate from COROS | Settings, Connections. RunHarness only reads from COROS |
| A different data folder | Set `RUNHARNESS_HOME` |

FIT files need Garmin's library, which has [its own licence](https://pypi.org/project/garmin-fit-sdk/). `uv run` in a clone
includes it. With `uvx`, use `--from "runharness[fit] @ git+https://github.com/0xdwe/runharness"`.

RunHarness is developed and used on macOS. The automatic tests are set up for macOS and Linux. On Linux, saving keys needs a keychain service such
as GNOME Keyring. Windows is untested, and reports are welcome.

## Please note

RunHarness is not a medical device and does not diagnose. Its limits are common coaching guides, and its recovery score has not
been validated. If something feels wrong, stop and see a professional.

## Development

```bash
uv run pytest -q
```

The tests use invented runners and a scripted AI. They never touch your keychain, your calendar or the network. [CLAUDE.md](CLAUDE.md)
holds the coaching and code rules, and [DESIGN.md](DESIGN.md) explains the interface.

## Licence

[AGPL-3.0](LICENSE). Use it, change it and share it. If you share a changed version, or run one as a service for others, share its
code too.

RunHarness is independent and not affiliated with Intervals.icu, Garmin, COROS, Anthropic, OpenAI or Bevel.
