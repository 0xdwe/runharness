# RunHarness design plan

Style reference: the Bevel health app. We borrow its patterns, not its artwork, mascot, name or icons.

## What Bevel does well, and what we take

Seen in Bevel's own App Store screens and help pages (December 2026).

| Bevel pattern | How we use it |
|---|---|
| A soft sky behind the top of the screen, fading into a pale canvas | The sky **is the coach's state**: blue is clear, amber is a pain stop, red is a medical stop |
| Three rings: strain, recovery, sleep | Week, Recovery, Sleep. Each has a word under it, so nobody has to interpret a number |
| One short coach card with an arrow to read more | The coach note. The arrow opens the debrief or the proposal |
| White cards, large corners, soft shadow, no outlines | Every group of information is one card |
| Score page: big number, "Normal range", a shaded normal band | Trends: rows that open in place, so nobody has to go into a page and back out |
| Workout page: warm-up, repeat, work, recovery as rows with a target | Every planned session |
| Near-black pill for the main action, floating tab bar with icons | One main action per screen |
| Home can be edited, and features can be hidden | "Edit this screen" on Today |

What we don't copy: Bevel opens with scores. RunHarness still opens with **the decision in large type**, because a target without
advice is the thing reviewers complained about ("a target strain each day, which you don't really know how to implement").

## Who it has to work for

| Runner | Moment | What they need | Where |
|---|---|---|---|
| Just finished | Tired, one hand, ten seconds | Rate the run in one tap, or type one sentence | RPE card on Today, chat |
| New to training | Doesn't know HRV or LTHR | Words before numbers, one instruction, plain explanations | Ring labels, "What it means" |
| Chasing a goal | Checking the week | What's next, what changed, days to race | Plan: this week, next week, season |
| Data lover | Wants the evidence | Every number, its normal range, its history, how it's calculated | Trends rows, run page |
| Hurt or unwell | Worried | No scores, no plan to chase, one clear next step | Amber or red sky, rings gone |
| First day | Empty app | Say what they want, in their own words | The question itself on Today, with six goal cards. AI and runs are optional and sit below |

## Rules

1. Decision first, then the action, then scores, then detail. One main button per screen.
2. A word before a number: "Normal for you" comes with every figure.
3. Detail is one tap away and never in the way.
4. A stop beats decoration. Scores disappear while a stop is active.
5. Colour never carries meaning alone. Chart colours are checked for colour blindness and contrast.
6. Touch targets are 44 px or more. Nothing overflows at 390 px. Light, dark and reduced motion all work.
7. No fonts, images or scripts from outside. The system font keeps it fast and private.

## Pictures

Our own line icons and drawings, in `static/app.js`. No logos of other companies: they come with their own rules of use.

| Picture | What it shows | Where |
|---|---|---|
| The mark: steps going up, the runner on top | RunHarness, and the coach speaking | Top bar, Today on a phone, chat, "From your coach", welcome, pairing |
| The road | The real plan: a hill per week, as high as that week is big, the runner where they are, the flag at the end | The goal card on Today |
| Session icons | Runner is easy, road is long, bolt is hard, dumbbell is strength, flag is a race. A tick is done, a moon is rest | Week circles, week strip, session cards, log, plan preview |
| Planned and ran | Two bars on one scale | The run page |
| One icon above a question or a warning | What it is about, before reading | Start, risk pop-up, stops |
| Hills and a path | Nothing to show yet | Welcome, empty Plan and Log |

- **An icon never stands alone.** In tests people guessed 88% of labelled icons right and 60% of the others.
- **Rings for a glance, bars to compare.** Bars are read faster, so weeks and "planned and ran" are bars.
- **A picture shows data or a state.** If it does neither, it only belongs on an empty page.
- **Text must fit** at 320 to 1440 px, in km and miles, also with one very long word as a race name.

Sources: [UserTesting](https://www.usertesting.com/blog/user-friendly-ui-icons/) and [Nielsen Norman Group](https://www.nngroup.com/articles/icon-usability/) on
icon labels, [the5krunner](https://the5krunner.com/2026/10/31/activity-rings-harder-to-read/) on rings and bars, [UbiFit](https://pmc.ncbi.nlm.nih.gov/articles/PMC2815473)
on a picture of the week keeping people active.

## Starting, and changing a plan

- **Start asks one thing per screen.** The goal in one line with "Not right?", a step marker, one question, one tap to answer. Every
  text box takes a full sentence. Back never loses an answer, and closing keeps the place.
- **Two questions are about the person:** what usually gets in the way, and why running matters. Both take one tap, "why" can be skipped, and it
  isn't asked when the first sentence already says it. The answers come back when they help: on a missed run, in the debrief and in the review.
- **A missed run** is met with kindness first ("That happens, and you don't have to catch up"), then the answer they already have, then one button.
- **The plan is shown before it counts.** Goal, the reason, a typical week with purpose and feel, the weekly shape, longest run and
  biggest week. A race time is always a range with what it is based on. Nothing is saved until "Start this plan".
- **A risk** is calm and blue: why, what could go wrong, and a better goal as the main card. "Keep my goal anyway" is the quiet button, and it
  asks once more. The same pop-up serves every other change: risk, advice, the safe version as the main button, "Do it anyway" below.
  A clearance question uses the amber sky, never red.
- **Dials:** Volume and Difficulty, five steps each, in words and not numbers. The preview follows, and the page keeps its place and
  focus. If a dial changes nothing, one line says why.
- **Today fits the goal:** a race gets a countdown, staying fit gets weeks in a row, a beginner gets "Week 3 of 12" and minutes. No
  km, heart rate, pace, empty rings or empty charts for a beginner.
- **Moving a session:** drag it to a day in a wide window, or open it and choose Move (phone and keyboard). A move that breaks a rule
  shows the reason, offers a better day as the main button, and "Move it anyway" unless a pain stop, a medical stop or easy-only days are active.
- **A week's distance or one workout,** set by tap, changes at once. Past a limit the risk pop-up comes first.
- **Every other change** opens a sheet and comes back as before and after, with Approve and Reject. Totals first, days folded.
- **Units:** the server converts to miles, the page only names the unit.

## Phone and browser window

One set of pages. Below 900 px everything stacks and the bar floats at the bottom, in reach of a thumb. From 900 px the same bar
moves to the top, pages use two columns, and Plan shows all seven days side by side with their sessions.

## Tokens

- **Canvas and cards:** `#f4f5f9` and white. Dark: `#0f1014` and `#1a1b21`. Corners 22 px, buttons fully round.
- **Entities:** week orange, recovery green, sleep indigo.
- **Intensity:** easy teal `#16998a`, moderate amber `#c27f0b`, hard rose `#d8456a`.
- **Type:** system font. Decision 34 px bold, card title 17 px semibold, body 16 to 17 px, figures rounded and tabular.
