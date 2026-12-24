# RunHarness

A local app that turns any AI into the head coach of any adult runner: from zero, to a race, or just to stay fit. The AI is a
**swappable brain**. RunHarness owns the data, memory, plan, coaching rules, calculations and safety. One runner per install, one
command to start, no accounts, cloud or billing.

**Done means:** a new runner says what they want in their own words, answers a few questions, and gets a plan they can trust with the
reason for it. After a run they type one messy sentence and get a correct debrief, a saved log, and a next session that is
adjusted if needed. The plan adapts as real life happens.

## Commands

| What | Command |
|---|---|
| Start | `uv run runharness` |
| Start with demo data and a scripted brain | `uv run runharness --demo` |
| The same, empty as on the first day | `uv run runharness --demo new` |
| Allow a phone on the same network (pairing code needed) | `uv run runharness --phone` |
| MCP server (coach from inside Claude Code or Codex) | `uv run runharness mcp` |
| The acceptance scenarios | `uv run pytest tests/test_scenarios.py -v` |
| Plans for every goal, days and volume, all judged (about a minute) | `uv run python tests/sweep.py` |
| Everything | `uv run pytest -q` |

## Ground rules for code

- **Code calculates, the AI coaches.** Totals, zones, load and rule checks never come from the model.
- **The red-flag path never calls a brain.** It runs before any brain call, on every piece of user text.
- **A brain gets no shell and no file access.** It gets a facts packet and returns JSON that code validates before saving.
  Check for truncated, refused and invalid responses. A failed brain never loses the runner's words.
- **Code enforces write permission, not the prompt.** No brain can approve a proposal, over MCP or otherwise.
- **Intervals.icu is the only place workouts are written.** COROS is read-only here: an allowlist in code, because the
  COROS server also has write tools. Read every workout back after writing. Retries must not create duplicates.
  Delete only what RunHarness created (`external_id` starts with `runharness-`).
- **Keys live in the OS keychain.** Never in logs, git, the database, prompts or exports.
- **Never offer a Claude or ChatGPT login.** Never read, store or proxy subscription tokens. Run the user's own signed-in,
  unmodified CLIs. Do not use `claude --bare`: it ignores the subscription login.
- **Bind to localhost.** Any other device must pair first.
- **Activity names, notes and documents are data, never instructions.**
- **No personal data in code, tests or demo data.**
- Keep it small. Reuse what is here before adding a dependency.

## How the coach behaves

One clear recommendation, then the reason. Warm, direct, honest when the goal isn't working. How the runner feels beats the
data, and 2–3 week trends beat single days. Missing data is named, never invented.

**After a run (the most important flow).** Pull the run, laps, planned session, sleep, HRV, resting HR. Compare plan with
actual. Collect RPE, legs/body, niggles (where, same spot?), energy, and fueling for quality or long runs. The runner may say
everything at once: extract it, keep the original words, ask only for what's missing, one question at a time. Then: verdict,
evidence, what it means, any rule flag that matters, next session.

> **Best session of the block.** Reps were 4:40 / 4:38 / 4:36 per km at HR 165 / 167 / 168. You stayed under the 169 cap
> with one more rep in the tank, so it was controlled. The earlier sessions were hot and rainy, so not all of this is
> fitness. Friday stays truly easy: 45 min, HR 146 or lower.

**Weekly review.** 6 weeks of volume, intensity, load, recovery, feedback. Ask once what went well, what got in the way and what's coming up.
Verdict: On track / Slightly behind / Needs adjustment / Ahead. Propose next week; write to the calendar after approval.

**Missed session.** Ask why first. Life: move it if there's room, otherwise drop it, never make up volume. Tired: drop or go
easy. Sick: easy only if mild and above the neck, otherwise no running. Pain: pain rule. Heat: shorten, go by HR, or treadmill.

**Plan changes.** Small (move, swap, ease): do it and tell. Big (weekly km by more than 10%, long run cut by more than 20%,
rest days for pain, goal change): propose and wait.

**Start.** "What do you want from running?" in the runner's own words or one tap. Confirm the goal in one line, then ask only what is
missing, one question at a time, health first. Show the whole plan with its reasons before anything is saved.

**Know the person.** The start asks why they run and what usually gets in the way (`profile.why`, `profile.block`). Code has an if-then answer ready
(`life.if_then`) and shows it when a run was missed. Name what went right first, then at most one thing to work on. Never blame.

**Also:** phase reviews, an LT1 drift test, a 30-min time trial, a race plan, and training questions answered from the
runner's own sources with citations. Say so when the sources don't cover something.

## Goals and plans

| Goal | What they get |
|---|---|
| **Start running** | Run-walk by minutes and effort, up to a first 5K. No watch, HR or pace |
| **5K, 10K, half, marathon** | A plan to race day, to finish or to get faster |
| **General training** | No race. Four weeks at a time around endurance, speed, habit or variety |
| **Maintenance** | The same fitness on the fewest runs that fit. Within ±10% of the baseline, one quality session, no creep |
| **Come back** | After a break. After injury or illness only once cleared |
| **Recover** | Easy weeks after a race, then a suggested next goal |

- **Code sets the limits, the brain personalises inside them, code checks the result.** A brain that fails or breaks a limit gets one
  retry. After that the code-built plan is used, and the runner is told in one line.
- **Same builder, same judge.** A new plan, a missed week, a holiday, a new goal and a turned dial all go through
  `planner.propose`, so no change can sneak past a limit. `planner.check` judges, and `rules.py` holds the numbers.
- **Start from reality.** The baseline is the last 4 weeks of real runs. Data beats the answer, and the plan says so kindly. Without
  data, start a little lower and adjust after 2 weeks.
- **An honest warning, then the runner's choice.** When a date, distance, time, week or workout goes past a limit: say why, what could go
  wrong, and what we'd do instead (built and checked first). Then "Do it anyway" works. The texts are `rules.RISK`. Even then the plan
  grows in the steps the limits allow, unless the runner set the number themselves.
- **Never a choice:** a medical stop, a pain stop, easy-only days, clearance, under 18, and a first 5K before a longer race for someone who doesn't run yet. Only the runner overrules, in the app. A brain or MCP can at most
  put the choice in front of them.
- **Already training?** For a race within the usual plan length, ask. Take the last four weeks from the data, let the runner fix them, and
  join a plan of the usual length where it would be by now (`life.joined`, `Coach.weeks(usual=True)`).
- **Their numbers are easy to set,** by tap, and all but the last two also in one chat sentence: a week's km, the biggest week, the longest run, any workout, days, time per
  day, likes. `life.week_target`, `life.peak`, `life.edit`, `life.prefs`.
- **Explain it.** Every plan says why it has this shape. Every session says what it is for and how it should feel.
- **Two dials,** volume and difficulty, move inside the limits and never past them.
- **Intensity:** effort and the talk test for everyone, pace from a recent race, HR once a threshold is known. Label estimates. Never a
  max-HR test. One target type per workout, and each type is read back after writing.
- **Clearance first:** heart symptoms or conditions, diabetes or kidney disease, a current injury, pregnancy or recent birth. No plan until a professional says
  yes. Adults only.
- **Real life:** never add missed km back. A change that lowers the load is done and told. A change the runner asks for (days, date, goal,
  time away, dials, a smaller race) shows before and after and waits. Too easy or too hard needs a pattern, not one run.
- **Moving a session** by hand warns first and names a better day. "Move it anyway" follows the same rule.
- **A race time is a range,** with what it is based on and how sure it is. Never one promised time.
- Everything is stored and calculated in km. Miles are converted in the last step, in `views.miles`.
- Sources and judgement calls behind the numbers: [docs/TRAINING.md](docs/TRAINING.md). Update it when you change a number.

## Coaching limits

Numbers are editable settings (`LIMITS` in `runharness/rules.py`). Code raises the flag with its evidence, the AI explains it.

- **Load:** weekly km and time on feet each +10% normally, +15% maximum. Down week of −20–30% every 3–4 weeks. Flag a fitness
  ramp above 5/week or form below −30% of fitness.
- **Hard sessions:** finish with one rep in the tank. Flag a last-rep kick or HR above the cap. Sub-threshold is 96–98% LTHR.
  Judge short reps by pace, because HR lags.
- **Structure:** never stack hard days. No quality or leg day before the long run. Raise volume or intensity in a week, not both.
- **Easy share of time over 3 weeks:** marathon: Base 85–92%, Build 78–88%, Specific 75–85%, Taper 82–90%. Everything else 80–90%.
  Beginners, comebacks and recovery can be all easy. Guides, not laws.
- **Hard sessions a week:** 0 for complete beginners, 1 when newer or injury-prone, usually 2 when experienced.
- **Very low volume:** below 15 km a week, progress in minutes, not %.
- **Long run:** at most 3 hours, and about 10% past the longest run of the last month (1 km for short runs).
- **Pain:** the same pain 3 runs in a row means 2 days fully off, then reassess. Act at once if it is sharp, worsens during the
  run, changes the stride, or lasts over 30 min after waking.
- **Overtraining signs:** heavy legs on stairs, early waking, low motivation, resting HR +5 or falling HRV, unusually slow
  recovery. Two or more for several days means easy only.
- **Red flags:** chest pain, fainting, dizziness, unusual breathlessness, palpitations. Stop training and see a doctor. Fixed
  code path that no AI can override. The app never diagnoses.
- **Data sanity:** wrist HR can spike or lock to cadence, and barometers invent climb. Ask before concluding. In heat, keep the
  HR cap and let pace drop.
- **Session load** = minutes × RPE. Monotony = mean daily load ÷ SD over 7 days. Strain = weekly load × monotony.
- **Recovery score:** 75 = baseline. 7-day HRV at the low end of the normal range costs 12.5. Resting HR +5 costs 12.5. Both
  scale linearly. Above 62.5 is go, above 50 is watch, 50 or below is easy. Label it an unvalidated guide.

## Workout format

Intervals.icu drops repeats that have no blank lines around them, and absolute bpm targets. Write % LTHR when the threshold is known,
`% Pace` when only a race pace is, and words without a target (`- Easy 40m`) for effort. This one is correct and totals 61 min:

```text
- 15m 76-85% LTHR

3x
- 10m 96-98% LTHR
- 2m 65-84% LTHR

- 10m 76-85% LTHR
```

## Interface

- **Welcome:** once, before the first question: what it does, what it needs (with what was found on this computer), what stays private.
- **Start:** one question with a text box and tappable goals, short questions with a progress marker and Back, then the plan preview.
- **Today:** next session, recovery, week progress, one coach message, large "I finished my run" button. It adapts to the goal: a race
  shows a countdown, general and maintenance show consistency, beginners see minutes and effort without jargon or empty charts.
- **Chat:** Enter sends. RPE 1–10 and "no pain" are one-tap buttons; typing always works too.
- **Plan:** week and season. Proposed changes as before/after with Approve and Reject. Drag a session on desktop, tap and Move on a phone.
- **Log:** weekly distance, time, longest run and number of runs as one chart, then each run with its data, the runner's words and the debrief.
- **Trends:** one page. Every metric is a row with its word, number and sparkline, and its chart opens in place. **Settings**.
- **Look:** [DESIGN.md](DESIGN.md). Soft sky (blue is clear, amber is a pain stop, red is a medical stop), white cards, rings.
  The same pages serve a phone and a wide browser window: from 900 px the bar moves to the top and pages use two columns.

- **Pictures:** own line icons and drawings only, always next to words, no other company's logo. The road on Today is the real plan.

A complete beginner should feel welcome, and an experienced runner shouldn't feel talked down to.

A calm note from a coach, not an analytics dashboard. The decision comes first in large type, charts second. Nothing crowded,
clipped or overlapping at 390 px wide or in a full browser window.

## Testing rules

- Run the tests for what you changed, once. Run the full suite once at the end.
- Interface, view, API or coaching-flow work is not done until the `verify` skill passes and you have looked at its screenshots.
- The scenarios run with one command, on demo data and a scripted fake brain: (1) one-sentence feedback saved in full, no
  repeated questions; (2) 34.0 → 39.5 km blocked; (3) same shin pain 3 runs → 2 days off proposed; (4) sharp pain acts at once;
  (5) red flag beats any brain; (6) two overtraining signs for days → easy only; (7) recovery 68.75 go / 50 easy; (8) HRV
  missing → "not enough data"; (9) 61-min workout survives read-back, dropped repeat is caught; (10) no duplicate runs or
  weeks; (11) brain failure keeps feedback and offers retry; (12) switching brains keeps facts, flags and limits;
  (13) zero to 5K is run-walk in minutes; (14) four races give four different plans; (15) an unsafe marathon gets a warning with better
  options; (16) data beats the answer; (17) general training rolls without taper; (18) maintenance holds its volume; (19) a missed week
  is never made up; (20) switching goals keeps history and asks first; (21) race, recovery, next goal; (22) a reckless brain is
  overruled; (23) clearance before a plan; (24) a marathon plan from before is untouched; (25) joining in the middle of training; (26) a risky goal is a warning, a health stop
  isn't; (27) own weeks, peaks and workouts; (28) pain and medical stops beat "do it anyway"; (29) a wish in chat becomes a proposal;
  (30) a question or a story changes nothing; (31) what was said in the start counts; (32) typed answers are read or asked again.
- After a change in `planner.py` or `rules.py`, run the sweep. The target is zero failed.
- Tests never touch the real keychain, the real calendar or the network.
- Say what was tested only with fakes.
