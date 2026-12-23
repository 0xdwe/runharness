# Where the training numbers come from

Every plan is built and checked in `runharness/planner.py`, inside the limits of `runharness/rules.py`. This page says which
numbers come from a source, which are adapted from one, and which are judgement. None of it is medical advice.

**Source** means the number is in the linked page. **Adapted** means the idea is there and we chose the exact number. **Judgement**
means we chose it, because we found no good source or because sources disagree. Change a judgement number when you know better, then
run `uv run python tests/sweep.py`.

The coaching guide is adapted from [claude-running-coach](https://github.com/ColinEberhardt/claude-running-coach) (MIT).

## Starting to run

| Number | Kind | From |
|---|---|---|
| 3 runs a week, rest days between, 5 min walking before and after, 1 min runs at first, 20 then 25, 28 and 30 min without a break | Source | [NHS Couch to 5K](https://www.nhs.uk/better-health/get-active/get-running-with-couch-to-5k/couch-to-5k-running-plan/) |
| The steps in between (`STAGES`), and where someone starts who can already run a few minutes (`FIRST_STAGE`) | Judgement | Smaller steps than the NHS plan in the middle, because that is where people drop out |
| A week is repeated when fewer than two of its runs happened | Judgement | |

## Weekly volume

| Number | Kind | From |
|---|---|---|
| +10% normally, +15% at most, a lighter week of −20 to −30% every 3 to 4 weeks | Source | Coaching guide and the project's own limits. The 10% rule is a convention, not a proven threshold |
| Growth above 30% in two weeks goes with more injuries | Source | [Nielsen 2014](https://pmc.ncbi.nlm.nih.gov/articles/PMC4060311) |
| Below 15 km a week: +15 minutes normally, +20 at most, instead of % | Judgement | 10% of 5 km is less than one kilometre, so a % limit says nothing there |
| What a race needs before a plan is offered (`need`, `long_need`): 5K 8 km a week, 10K 14, half 22, marathon 34 with a long run near 25 km or about 2 h 40 | Judgement | The marathon numbers sit near common beginner advice: [TrainingPeaks](https://trainingpeaks.com/blog/weekly-mileage-before-starting-a-marathon-training-program), [REI](https://www.rei.com/learn/expert-advice/training-for-your-first-marathon) |
| What a plan aims for (`aim`, `mult`) and how much each volume dial step adds | Judgement | |

## Long runs

| Number | Kind | From |
|---|---|---|
| No single run more than about 10% longer than the longest of the last 30 days | Source | [BJSM 2025](https://pubmed.ncbi.nlm.nih.gov/40623829/). For short runs we allow 1 km, which is judgement |
| 25 to 30% of the week, and a cap near 2.5 to 3 hours | Adapted | Daniels, second hand: [Laura Norris](https://lauranorrisrunning.com/three-hour-long-run-marathon-training/), [Outside](https://www.outsideonline.com/health/running/training-advice/running-101/mastering-the-long-run/). With 3 or 4 running days the share has to be higher |
| Caps per race: 5K 80 min, 10K 100, half 135, marathon 180 | Judgement | |
| Never two runs of more than 2 h 30 in a row, one week after the other | Judgement | The week between them has a long run about a quarter shorter |
| At most 50 min on the days next to a long run of 90 min or more, and no weekday run past 62% of the long run | Judgement | Distance belongs in the long run, not in long plods during the week |
| 30 g of carbs every 30 to 40 min on runs of 90 min or more | Source | 30 to 60 g an hour for 1 to 2.5 hours: [Jeukendrup 2014](https://pubmed.ncbi.nlm.nih.gov/24791914/) |

## Hard sessions

| Number | Kind | From |
|---|---|---|
| 0 for complete beginners, 1 when newer or injury-prone, usually 2 when experienced | Source | The project brief and the coaching guide |
| Hills and strides first, then threshold, then race effort, then sharpening | Source | Coaching guide |
| Session sizes and rep lengths (`SIZE`) | Judgement | With two hard days in a week, the second one is about 45% of the size |
| Marathon: the last very long run is three weeks before the race | Judgement | Follows from a taper of 2 to 3 weeks |
| Race effort inside the long run every other week, growing towards the race | Judgement | |
| Easy share 80 to 90%. Marathon plans keep their own phase bands | Source | The project brief |
| Maintenance: one quality session, volume within 10% | Adapted | [Spiering 2021](https://pubmed.ncbi.nlm.nih.gov/33629972): intensity matters most when volume is cut |

## Races, recovery and coming back

| Number | Kind | From |
|---|---|---|
| Taper of 1 to 2 weeks, 2 to 3 for the marathon | Source | Coaching guide. The share per week is judgement |
| Days off after a race: 3 after a 5K, 4 after a 10K, 5 after a half, 8 after a marathon | Adapted | [COROS](https://coros.com/stories/coros-coaches/post-marathon-recovery-how-long-does-it-take): 2 to 3 days up to 10K, 4 to 5 after a half, 1 to 2 weeks after a marathon. [Hal Higdon](https://www.halhigdon.com/training/post-marathon-recovery/) starts sooner after a marathon |
| Easy weeks after that, as a share of usual (`AFTER`) | Judgement | |
| First week after a break (`BACK`): 90% after 1 week, 70% after 2, 50% after 3 to 4, 40% up to 8, then a third. A fifth less after injury or illness | Adapted | Daniels' 50% then 75%, second hand: [Laura Norris](https://lauranorrisrunning.com/how-quickly-is-running-fitness-lost/). The steps in between are judgement |
| After an injury or illness of 4 weeks or more: walk breaks for four weeks, running without them from week 5 in steps of about 10% of the usual volume (at least 1.5 km), a fourth day from week 7, strides after week 8, hard running after week 9, a lighter week every fourth. Below about 10 km a week the running parts get shorter too | Adapted | The idea of run-walk and small steps: [Berkshire Healthcare NHS](https://www.berkshirehealthcare.nhs.uk/advice/return-to-running-programme), [Oxford University Hospitals](https://www.ouh.nhs.uk/media/tinj0s3i/86729running.pdf). The minutes are judgement |
| Steps on the way back: a quarter of usual a week, and at least 3 km when usual is small | Judgement | |
| Mild and above the neck: easy only. Fever, chest or stomach: no running | Source | [Mayo Clinic](https://www.mayoclinic.org/healthy-lifestyle/fitness/expert-answers/exercise/faq-20058494) |
| Pregnancy and recent birth: cleared by a professional first | Source | Return at about 12 weeks at the earliest, second hand: [NHS leaflet](https://mft.nhs.uk/app/uploads/sites/4/2022/08/Returning-to-exercise-postnatal-period.pdf). The app makes no plan of its own for this |

## How the coach asks and talks

| What it does | Kind | From |
|---|---|---|
| Asks about diabetes and kidney disease as well as the heart, and wants a doctor's yes first | Adapted | The ACSM's screening looks at current activity, symptoms, known heart, metabolic or kidney disease, and how hard someone wants to go: [Riebe 2015](https://doi.org/10.1249/MSS.0000000000000664). We ask everyone, also people who already train, which is stricter |
| Asks what usually gets in the way, has an "if this, then that" answer ready, and shows it again when a run was missed | Adapted | If-then plans raised activity a little when people were reminded of them (0.25, 95% CI 0.05 to 0.45, 13 trials): [Silva 2018](https://doi.org/10.1371/journal.pone.0206294). The answers themselves are judgement |
| Asks why running matters to them | Judgement | Common on running coaches' intake forms. We found no certification's own form |
| Names something good first, and treats one bad run as information | Source | Jack Daniels: stay positive, expect ups and downs, and [a good run is never a fluke](https://us.humankinetics.com/blogs/excerpt/the-basic-laws-of-running-according-to-jack-daniels) |
| Keeps a big dream and makes the next step smaller | Source | [TrainingPeaks](https://www.trainingpeaks.com/coach-blog/what-to-do-when-your-athlete-sets-an-impossible-goal/) |
| Two race plans: A fits today's fitness, B is still a good day. Without two goal times they go by effort | Source | [McMillan](https://www.mcmillanrunning.com/the-two-plan-rule-of-racing-part-2/). When to switch is judgement |
| After a race: what did you learn, what would you do differently, and feeling flat is normal | Source | [CTS](https://trainright.com/post-event-blues/) |
| Medicine, supplements and diets go to a doctor or dietitian | Source | [UESCA](https://uesca.com/navigating-client-questions/) on what a running coach refers on |

## Joining in the middle of training, and the runner's own numbers

| Number | Kind | From |
|---|---|---|
| Asked "Are you already training for it?" when the race is within the usual plan length | Judgement | Later than that, nobody is in the middle of a plan yet |
| Somebody in training starts from their best recent week, at most 12% above the second best. The week they join in counts as such a week | Judgement | One runaway week is not a level, and a half-finished week is not a break |
| A race needs 97% of `need` or `long_need` before the plan comes without a warning | Judgement | Sessions come in steps of five minutes, so 24.9 km is 25 km |
| With the runner's own biggest week, normal growth is up to 9% a week. Past that they see the risk first, and after their yes the weeks climb evenly to the number, with the lighter weeks kept at 77% | Judgement | The limits stay the advice. The number is the runner's |
| A week the runner set lapses when the two weeks before it reach less than 80% of what they were then | Judgement | After illness or a break, an old target is no longer what they said yes to |

## Paces and the expected race range

| Number | Kind | From |
|---|---|---|
| One race predicts another with Riegel's formula, exponent 1.06 up to the half | Source | [Vickers and Vertosick 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC5000509) |
| Marathon exponent 1.07 to 1.14, depending on weekly km | Adapted | The same study: the usual formula is more than 10 minutes too fast for half of marathon runners |
| Marathon range from only an easy pace: 4% slower, or 10% slower below 45 km a week | Judgement | An easy pace says little about 42 km |
| Width of the range, and how much training may improve it | Judgement | At most 2% faster over a long plan, and the slow side is wider, because races go worse than the formula more often than better |
| Zones as % of threshold pace, and easy pace at about 78% of threshold speed | Judgement | Labelled as estimates in the app |
| "Too easy" or "too hard": the last runs together must show it, or three days of saying so | Judgement | |
