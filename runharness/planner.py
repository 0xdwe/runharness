"""Any goal in, a whole plan out: every week and every session, built from the limits and then judged against them.

`build` makes the plan in code. `check` is the judge. A brain may steer the build through `tune`, and the same judge decides
whether the runner ever sees it. Where the numbers come from is written down in docs/TRAINING.md.
"""
from datetime import date
from functools import lru_cache
from itertools import combinations
from math import log
from statistics import mean

from . import plan, rules, workout
from .calc import D, add_days, hm, monday, pace
from .plan import WD, day_name
from .rules import flag
from .workout import RUN_KINDS, is_hard

GOALS = {"start": "Start running", "race": "Train for a race", "general": "Get fitter, no race", "maintain": "Keep my fitness", "comeback": "Come back after a break", "recover": "Recover from a race"}
FOCUS = {"endurance": "endurance", "speed": "speed", "habit": "a steady habit", "variety": "variety"}
LEVELS = ("starting", "new", "regular", "experienced")
EASY_PACE = {"starting": 480, "new": 435, "regular": 390, "experienced": 345}  # seconds per km until real runs say otherwise

# need: weekly km and long run the plan must reach, or it is declined. aim: what it tries to reach. taper: share of normal volume, race week first.
RACE = {5: dict(name="5K", mult=1.25, need=8, aim=12, long_need=4.5, long_km=12, long_min=80, extra=0, taper=(.6,), specific=3, build=5, usual=(8, 12)),
        10: dict(name="10K", mult=1.35, need=14, aim=20, long_need=7.5, long_km=15, long_min=100, extra=.02, taper=(.55, .8), specific=3, build=5, usual=(8, 12)),
        21: dict(name="half marathon", mult=1.32, need=22, aim=30, long_need=14, long_km=21, long_min=135, extra=.07, taper=(.45, .72), specific=4, build=6, usual=(12, 16)),
        42: dict(name="marathon", mult=1.7, need=34, aim=52, long_need=25, long_km=31, long_min=180, extra=.13, taper=(.35, .55, .75), specific=5, build=7, usual=(16, 20))}
KM = {5: 5, 10: 10, 21: 21.1, 42: 42.2}
SHARE = {1: 1, 2: .55, 3: .43, 4: .36, 5: .32, 6: .29}  # the long run's part of the week, by number of runs
RUNS = ((275, 6), (205, 5), (140, 4), (65, 3), (0, 2))  # weekly minutes needed before another running day makes sense

# Key sessions by race and phase, in the order they rotate. With two hard days a week, the first two are both used.
MENU = {5: {"Base": ("hills", "fartlek"), "Build": ("intervals", "sub_t", "intervals"), "Specific": ("intervals", "tempo", "intervals"), "Taper": ("intervals",)},
        10: {"Base": ("hills", "tempo"), "Build": ("sub_t", "intervals", "sub_t"), "Specific": ("tenk", "sub_t", "tenk"), "Taper": ("tenk",)},
        21: {"Base": ("tempo", "hills"), "Build": ("sub_t", "tempo", "sub_t"), "Specific": ("hm", "sub_t"), "Taper": ("hm",)},
        42: {"Base": ("hills", "sub_t"), "Build": ("sub_t", "tempo", "sub_t"), "Specific": ("sub_t", "mp"), "Taper": ("mp",)}}
FINISH = {"Base": (), "Build": ("tempo", "fartlek"), "Taper": ("fartlek",)}  # to finish well: fewer kinds of hard, later in the plan
FOCUS_MENU = {"endurance": ("tempo", "hills", "sub_t"), "speed": ("hills", "intervals", "fartlek", "intervals"), "habit": (), "variety": ("hills", "tempo", "fartlek", "intervals")}
FREE = ("hills", "fartlek")
KEEP_MENU = ("sub_t", "intervals", "tempo", "fartlek")
SWAP = {"intervals": ("hills", "fartlek", "tempo"), "tenk": ("sub_t", "tempo", "fartlek"), "hills": ("fartlek", "tempo"), "fartlek": ("hills", "tempo"), "tempo": ("sub_t", "fartlek"), "sub_t": ("tempo", "fartlek"),
        "hm": ("tempo", "sub_t"), "mp": ("tempo", "sub_t")}
# kind: (share of weekly minutes, least and most work minutes, rep lengths as the phase goes on, rest)
SIZE = {"sub_t": (.12, 12, 40, (5, 6, 8, 10), 2), "tempo": (.11, 10, 36, (8, 10, 12, 15), 3), "intervals": (.095, 8, 24, (2, 3, 3, 4), 2), "tenk": (.115, 12, 32, (4, 5, 6), 2),
        "hm": (.14, 16, 48, (8, 10, 12, 15), 3), "mp": (.15, 16, 60, (12, 15, 20), 3), "hills": (.035, 4.5, 9, (.75, .75, 1), 2), "fartlek": (.06, 6, 16, (1, 1, 2), 1.5)}

# Run-walk weeks: (repeats, minutes running, minutes walking). Start, end and pace of change follow NHS Couch to 5K, with smaller steps in the middle.
STAGES = ((8, 1, 1.5), (6, 1.5, 2), (6, 2, 2), (5, 3, 2), (4, 5, 2.5), (3, 7, 2), (2, 10, 2), (1, 20, 0), (1, 25, 0), (1, 28, 0), (1, 30, 0))
FIRST_STAGE = ((20, 8), (10, 6), (5, 4), (3, 3), (1, 1), (0, 0))  # minutes you can run without stopping -> where to start
BACK = {1: .9, 2: .7, 3: .5, 4: .5}  # weeks off -> first week back, as a share of what was usual. 5 to 8 weeks .4, longer .33
AFTER = {5: (3, (.6,)), 10: (4, (.6, .8)), 21: (5, (.4, .6, .75)), 42: (8, (0, .25, .4, .6))}  # race -> days fully off, then easy weeks as a share of usual

HEAL = ((6, 3, 1.5), (6, 4, 1.5), (4, 7, 1), (2, 10, 1))  # first four weeks after an injury: (repeats, minutes running, minutes walking). The fourth is a lighter one
VERY_LONG = 150  # minutes: a run like this is never planned two weeks in a row

r5 = lambda x: 5 * round(x / 5)


def race_class(km):
    return 5 if km <= 7.5 else 10 if km <= 15 else 21 if km <= 30 else 42


def race_name(km):
    return next((RACE[k]["name"] for k, v in KM.items() if abs(v - km) < 0.3), f"{km:g} km race")


def long_name(d):
    return f"{D(d).day} {D(d):%B %Y}"


def ready(p):
    """The profile with every field the engine reads."""
    p = {**plan.PROFILE, **p}
    p["days"] = [d for d in WD if d in p["days"]] or ["Tue", "Thu", "Sun"]
    if p["long_day"] not in p["days"]:
        p["long_day"] = next((d for d in ("Sun", "Sat") if d in p["days"]), p["days"][-1])
    p["easy_pace_secs"] = p.get("easy_pace_secs") or EASY_PACE[p["level"]]
    p["dials"] = {"volume": 0, "difficulty": 0, **(p.get("dials") or {})}
    return p


# ---------------------------------------------------------------- where the runner is now
def baseline(weeks, today, start, easy, said_km=None, mid=False):
    """What the last four finished weeks really were. Data beats what the runner says; without data we start a little lower.

    `mid`: a plan is running. Then the level is the best recent week and not the mean, or every rebuild would lose ground.
    """
    m = monday(today)
    past = [weeks.get(add_days(m, -7 * i)) or {} for i in range(1, 13)]
    kms = [w.get("km") or 0 for w in past]
    if sum(k > 0 for k in kms[:4]) >= 2 or sum(k > 0 for k in kms) >= 4 or mid and any(kms[:2]):
        km, now = round(mean(kms[:4]), 1), weeks.get(m) or {}
        off = next((i for i, k in enumerate(kms) if k > 0), 12)
        usual = max(round(mean(kms[i:i + 4]), 1) for i in range(9))
        hist = {add_days(m, -7 * (i + 1)): {"km": w.get("km") or 0, "minutes": w.get("minutes") or 0, "hard_min": w["hard_min"] if "hard_min" in w else round((w.get("split") or [0, 0, 0])[2] / 60)} for i, w in enumerate(past) if i < 11}
        if start > m:  # the week we're in is still running: count it the way it will probably end
            hist[m] = {"km": max(now.get("km") or 0, 0 if mid else km), "minutes": max(now.get("minutes") or 0, 0 if mid else mean((w.get("minutes") or 0) for w in past[:4])), "hard_min": now.get("hard_min") or 0}
        line = ([hist[m]["km"]] if start > m and mid else []) + kms
        spm = sum(w.get("minutes") or 0 for w in past[:4]) / sum(kms[:4]) if sum(kms[:4]) else easy / 60
        if mid:
            off = next((i for i, k in enumerate(line) if k > 0), 12)
            top = sorted(line[off:off + 4], reverse=True) + [0]
            usual = min(top[0], 1.12 * top[1]) if top[1] else top[0]  # one runaway week is not a new level
            km = round(usual if line[0] >= .65 * usual else mean(line[:4]), 1)
        runs = [w["runs"] for w in past[:4] if w.get("runs")]
        since = next((i for i in range(11) if line[i + 1] and line[i] <= .83 * line[i + 1]), min(next((i for i, k in enumerate(line) if not k), 12), 3)) if mid else 0
        return {"km": km, "minutes": round(km * spm), "longest_km": max([w.get("longest_km") or 0 for w in past[:4]] + [now.get("longest_km") or 0]), "runs": round(mean(runs)) if runs else 0, "since_down": since,
                "usual_km": round(usual, 1), "off_weeks": off, "back": line[0] < .65 * usual and usual > 1.1 * km, "history": hist, "source": "data", "said_km": said_km}
    km = round((said_km or 0) * .95, 1)
    return {"km": km, "minutes": round(km * easy / 60), "longest_km": 0, "runs": 0, "usual_km": km, "off_weeks": 0, "back": False, "said_km": said_km, "since_down": 0,
            "history": {add_days(start, -7 * i): {"km": km, "minutes": round(km * easy / 60), "hard_min": 0} for i in (1, 2)} if km else {}, "source": "said" if said_km else "none"}


# ---------------------------------------------------------------- how hard, how often
def most_hard(p):
    """The ceiling the checker uses: hard days in a week, long runs with race-effort blocks included."""
    if p["goal"]["kind"] in ("start", "recover") or p["level"] == "starting":
        return 0
    return 1 if p["level"] == "new" or p.get("injury_prone") or p["goal"]["kind"] in ("maintain", "comeback") else 2


def want_hard(p, km, phase):
    g, diff = p["goal"], p["dials"]["difficulty"]
    top = most_hard(p)
    if g["kind"] == "general" and g.get("focus") == "habit":
        return min(top, 1) if diff > 0 else 0
    two = top == 2 and len(p["days"]) >= 4 and km >= 28 and g.get("aim") != "finish" and (p["level"] == "experienced" and diff >= 0 or diff > 0)
    n = 2 if two and phase in ("Build", "Specific", "Steady") else min(top, 1)
    return max(0, n - (diff <= -2))


def menu(p, phase, tune):
    g = p["goal"]
    if g["kind"] == "race":
        k = race_class(g["km"])
        kinds = MENU[k][phase]
        if g.get("aim") == "finish":
            kinds = FINISH.get(phase) if phase != "Specific" else {5: ("fartlek", "tempo"), 10: ("tempo", "tenk"), 21: ("hm", "tempo"), 42: ("tempo",)}[k]
    else:
        kinds = FOCUS_MENU[g.get("focus") or "endurance"] if g["kind"] == "general" else KEEP_MENU if g["kind"] == "maintain" else ("fartlek", "tempo")
    if tune.get("use") and phase in ("Base", "Build", "Steady", "Return") and kinds:
        kinds = tuple(k for k in tune["use"] if k in SIZE) or kinds
    avoid = set(p.get("avoid") or []) | ({"hills"} if p.get("terrain") in ("flat", "treadmill") else set())
    return tuple(next((x for x in (k, *SWAP[k]) if x not in avoid), None) for k in kinds)


def sized(kind, minutes, p, progress, short=False):
    """(kind, reps, work, rest, ends) that suits this week, or None when the week is too small for it."""
    share, least, most, lens, rest = SIZE[kind]
    progress *= .5 if p["level"] == "new" else 1
    length = lens[min(int(progress * len(lens)), len(lens) - 1)]
    total = share * minutes * (.78 + .22 * progress) * (1 + .12 * p["dials"]["difficulty"]) * (.6 if short else 1)
    if total * 1.4 < least * (.6 if short else 1):
        return None
    total = min(max(total, least * (.6 if short else 1)), most)
    if kind in ("tempo", "mp", "hm") and total < 1.6 * length:
        length = r5(total) or 5
    elif kind in ("sub_t", "tenk", "intervals"):  # the rep length that comes closest, so that rounding never makes the work smaller
        length = min((x for x in lens if x <= length), key=lambda x: (abs(round(total / x) * x - total), -x))
    reps = max(1 if kind in ("tempo", "mp", "hm") else 4 if kind == "hills" or kind == "intervals" and length <= 2 else 5 if kind == "fartlek" else 2, round(total / length))
    if kind == "hills":
        reps = min(reps, 8 if progress < .34 else 10)
    ends, room = (15, 10), p.get("max_min") or 999
    size = lambda: sum(ends) + reps * (length + rest)
    if size() > room:
        ends = (10, 5)
    while size() > room and reps > 1:
        reps -= 1
    return (kind, reps, length, rest if reps > 1 or kind in ("hills", "fartlek") else 0, ends) if size() <= room + 1 else None


def pick_hard(p, phase, i, progress, minutes, km, tune, short, blocks=False):
    """The week's hard sessions, and race-effort blocks for the long run when this is a week for them."""
    n, g, at = want_hard(p, km, phase), p["goal"], None
    half = phase == "Specific" and g["kind"] == "race" and race_class(g["km"]) == 21
    if n == 2 and (phase == "Build" and not i or half and not blocks):  # one new thing at a time, and a big race-pace session stands alone
        n = 1
    if g.get("aim") == "finish":
        minutes = .8 * minutes
    if short:
        n = min(n, 1)
    kinds = [k for k in menu(p, phase, tune) if k]
    if not n or not kinds:
        return [], None
    k = race_class(g["km"]) if g["kind"] == "race" else 0
    if blocks and phase == "Specific" and k >= 21 and not short and not (k == 21 and g.get("aim") == "finish"):
        zone = "mp" if k == 42 else "hm"
        total = min(max(minutes * ((.1 if k == 42 else .05) + .08 * progress), 16), 60 if k == 42 else 45) * (.7 if g.get("aim") == "finish" else 1)
        length = 10 if total < 30 else 15 if total < 50 else 20
        at = (zone, max(1, round(total / length)), length, 3)
        n -= 1
    chosen = list(dict.fromkeys(kinds))[:2] if n == 2 else [kinds[i % len(kinds)]][:n]
    if n == 2 and i % 2 and phase == "Build" and not tune.get("use") and not {"fartlek", "intervals"} & {*(p.get("avoid") or []), chosen[0]}:
        chosen[1:] = ["fartlek"]  # the small second session changes, the main one keeps building
    if at and chosen and chosen[0] in ("mp", "hm"):
        chosen = ["sub_t"]
    return [q for q in (sized(x, minutes * (.45 if j or at else 1), p, progress, short) for j, x in enumerate(chosen)) if q], at


# ---------------------------------------------------------------- one week
def far(a, b):
    return min((a - b) % 7, (b - a) % 7)


@lru_cache(1024)
def layout(days, long_day, n, want):
    """Which days to run and which of them are hard: rest spread evenly, hard days apart and never next to the long run."""
    long, others = WD.index(long_day), [WD.index(d) for d in days if d != long_day]
    best = None
    for rest in combinations(others, max(0, min(n, len(days)) - 1)):
        on = sorted((*rest, long))
        gaps = sorted((b - a) % 7 or 7 for a, b in zip(on, on[1:] + on[:1]))
        hard = ()
        for k in range(min(want, len(rest)), 0, -1):
            ok = [c for c in combinations(rest, k) if all(far(x, long) > 1 for x in c) and all(far(x, y) > 1 for x, y in combinations(c, 2))]
            if ok:
                hard = max(ok, key=lambda c: sorted(far(x, y) for x, y in combinations((*c, long), 2)))
                break
        score = (len(hard), gaps)
        if not best or score > best[0]:
            best = (score, on, list(hard))
    return tuple(best[1]), tuple(best[2])


def easy_floor(p, phase):
    return rules.easy_band(p, phase)[0]


def fill_week(p, lim, wk, km, long_min, hard, at, n, days, phase, strides=False, hard_days=None, plain=False, trim=.95, midweek=False):
    """Sessions for one week. The long run and the hard days go in first, and easy running fills the rest."""
    make = lambda d, *a, **k: plan.make(p, lim, add_days(wk, d), *a, **k)
    total = km * p["easy_pace_secs"] / 60
    long_day = p["long_day"] if p["long_day"] in days else days[-1]
    budget = (100 - easy_floor(p, phase)) / 100 * total * trim
    while (at or hard) and (at[1] * at[2] if at else 0) + sum(r * w for _, r, w, *_ in hard) > budget:  # keep the easy share: shrink the biggest part first
        if (len(hard) > 1 or at and hard) and hard[-1][1] > (5 if hard[-1][0] in FREE else 2):
            hard = [*hard[:-1], (hard[-1][0], hard[-1][1] - 1, *hard[-1][2:])]
        elif len(hard) > 1 or at and hard:
            hard = hard[:-1]
        elif at and at[1] * at[2] >= sum(r * w for _, r, w, *_ in hard):
            at = (at[0], at[1] - 1, at[2], at[3]) if at[1] > 1 else (at[0], 1, at[2] - 5, 0) if at[2] > 10 else None
        else:
            k, r, w, rest, ends = hard[0]
            hard = [(k, r - 1, w, rest, ends)] if r > (4 if k in ("hills", "fartlek") else 1) else [(k, 1, w - 2, rest, ends)] if w > 8 else []
    on, spots = layout(tuple(days), long_day, n, len(hard))
    if hard_days and hard:
        spots = [WD.index(d) for d in hard_days if d in WD][:max(len(hard), len(hard_days))]
        hard = (hard * len(spots))[:len(spots)]
        on = sorted(set(on) | set(spots))
    long = WD.index(long_day)
    out = []
    if at and long_min >= at[1] * (at[2] + at[3]) + 30:
        out.append(make(long, "long", long_min, at[1], at[2], at[3], at=at[0]))
    else:
        out.append(make(long, "easy" if plain else "long", long_min))
    for d, (kind, reps, work, rest, ends) in zip(spots, hard):
        if d != long:
            out.append(make(d, kind, 0, reps, work, rest, ends=ends))
    left, easy = total - sum(s["minutes"] for s in out), [d for d in on if d != long and d not in spots[:len(hard)]]
    top = min(p.get("max_min") or 90, 90 if total > 330 else 70, max(long_min, 20))
    if p["goal"]["kind"] == "race":
        top = min(top, max(5 * round(.62 * long_min / 5), 45 if long_min >= 60 else 30))  # distance belongs in the long run, not in long plods on Tuesday
    cap = {d: min(top, 50) if long_min >= 90 and far(d, long) == 1 and len(easy) > 1 else top for d in easy}  # short on the days around a long run
    least = 20
    while easy and left < least * len(easy) * .9:  # too little left for that many runs: fewer runs, not tiny ones
        easy.remove(min(easy, key=lambda d: min([far(d, x) for x in on if x != d] or [7])))
    fives, m5 = round(left / 5) - 4 * len(easy), {d: 4 for d in easy}
    lively = next((d for d in easy if not any((x - d) % 7 == 1 for x in (*spots, long))), next((d for d in easy if (d - long) % 7 != 1), easy[0] if easy else None)) if strides else None
    mid = max(easy, key=lambda d: (min(far(d, x) for x in (*spots[:len(hard)], long)), -abs(d - 2))) if midweek and len(easy) >= 3 else None  # one easy run grows into a longer one midweek
    while fives > 0 and (free := [d for d in easy if 5 * (m5[d] + 1) <= cap[d]]):
        m5[min(free, key=lambda d: m5[d] / (1.5 if d == mid else 1))] += 1
        fives -= 1
    for d in easy:
        m = 5 * m5[d]
        out.append(make(d, "strides", max(m, 25), 6 if m >= 40 else 4) if d == lively else make(d, "easy", m))
    for name in p.get("strength_days") or []:
        d = WD.index(name)
        if (d + 1) % 7 != long and not any(x["date"] == add_days(wk, d) and is_hard(x) for x in out):
            out.append(make(d, "strength", 30 if p["level"] in ("starting", "new") else 40))
    return sorted(out, key=lambda s: s["date"])


def add_race(p, lim, sessions, day, km, name, main):
    """Put a race into a week and clear the space around it."""
    g, rng = p["goal"], race_range(p, km, 0 if km < 30 else 40)
    secs = g.get("secs") if main and g.get("secs") else (rng["low"] + rng["high"]) / 2 if rng else km * p["easy_pace_secs"] * (.9 if km < 30 else 1)
    mins, keep = round(secs / 60), []
    for s in sessions:
        gap = (D(s["date"]) - D(day)).days
        if gap == 0 or main and (gap > 0 or gap == -1) or gap == 1 and km > 7.5:
            continue
        if gap == -1 and s["kind"] in RUN_KINDS:
            s = plan.make(p, lim, s["date"], "easy", 25)
        if not main and is_hard(s) or s["kind"] == "long" and abs(gap) < 3 or s["kind"] == "strength" and -3 < gap < 2:
            if s["kind"] == "strength":
                continue
            s = plan.make(p, lim, s["date"], "easy", min(s["minutes"], 40))
        keep.append(s)
    race = {**plan.make(p, lim, day, "race", mins, km=km), "cues": race_cues(p, km, secs if main and g.get("secs") or rng and rng["sure"] != "a first guess" else None, main)}
    return sorted(keep + [{**race, "title": name or race_name(km)[0].upper() + race_name(km)[1:], "main": main}], key=lambda s: s["date"])


def race_cues(p, km, secs, main):
    """How to run the day, in two or three lines."""
    if not main:
        return ["Run this one strong but not all out. It's practice for the big day."]
    at = f"about {pace(secs / km, 1)} per km" if secs else "an effort you could hold for much longer"
    if km > 30:
        return [f"The first 10 km at {f'no faster than {pace(secs / km, 1)} per km' if secs else 'your easy effort'}. It should feel too slow.", "Eat and drink from the first half hour, the way you practised.", "Walking through the drink stations is fine, and often not slower."]
    if km > 15:
        return [f"The first 3 km a little slower than {at}, then settle into it.", "Take a gel, or what you practised, after about 40 and 75 minutes.", "If you still feel good with 5 km to go, that's the moment to push."]
    return [f"The first kilometre a little slower than you want, then {at}.", "The middle is where it's won: stay with the effort. Empty the tank in the last kilometre."]


# ---------------------------------------------------------------- the runner's own numbers
OWNED = {"week_km", "week_minutes", "week_back", "both_up", "long_spike", "long_twice", "too_long"}  # what a week set by the runner may break, after a warning


def target(p, wk, hist):
    """The km the runner set for this week, or None. It lapses when the weeks before it were much smaller than when they set it."""
    t = (p.get("targets") or {}).get(wk)
    before = max((hist.get(add_days(wk, -7 * i)) or {}).get("km") or 0 for i in (1, 2))
    return t if t and before >= .8 * t["from"] else None


def steep(p, built, base):
    """Week by week to a peak that normal steps don't reach. Only ever made after the runner saw the risk and said yes."""
    r = RACE[race_class(p["goal"]["km"])] if p["goal"]["kind"] == "race" else {"taper": ()}
    rows = [w for w in built["weeks"] if w["sessions"] and (w["left"] is None or w["left"] >= len(r["taper"]))]
    up, out, before = [w for w in rows if not w["down"]], {}, base["km"]
    if not up:
        return {}
    climb = lambda now, top, i: now * (top / now) ** ((i + 1) / len(up)) if top and now and top > now else None
    i = 0
    for w in rows:
        km, long = climb(max(base["km"], 1), p.get("peak_km"), i), climb(base["longest_km"] or w["long_km"], p.get("peak_long"), i)
        part = .77 if w["down"] else 1
        out[w["week"]] = {"km": round((km or w["km"] / part) * part, 1), "long": round((long or w["long_km"] / part) * part, 1), "from": round(before, 1)}
        i += not w["down"]
        before = max(before, out[w["week"]]["km"]) if w["down"] else out[w["week"]]["km"]
    return out


# ---------------------------------------------------------------- the whole plan
def outline(g, start, weeks):
    """Weeks with their phase and, near a race, their share of normal volume. A rebuilt plan keeps the phases it began with."""
    first = monday(start)
    if g["kind"] != "race":
        name = {"general": "Steady", "maintain": "Steady", "comeback": "Return", "recover": "Recovery"}[g["kind"]]
        return [{"week": add_days(first, 7 * i), "phase": name, "left": None, "cut": None, "at": 0} for i in range(weeks)]
    r, first = RACE[race_class(g["km"])], min(first, monday(g.get("since") or start))
    n = (D(monday(g["date"])) - D(first)).days // 7
    m = n + 1 - len(r["taper"])
    spec = min(r["specific"], max(1, round(m * .3))) if m >= 2 else max(m, 0)
    build = min(r["build"], round((m - spec) * .62)) if m > spec else 0
    names = ["Base"] * (m - spec - build) + ["Build"] * build + ["Specific"] * spec
    out = []
    for i in range(n + 1):
        left, phase = n - i, names[i] if i < m else "Taper"
        same = [j for j, x in enumerate(names) if x == phase]
        out.append({"week": add_days(first, 7 * i), "phase": phase, "left": left, "cut": r["taper"][left] if left < len(r["taper"]) else None,
                    "at": (i - same[0]) / max(1, len(same) - 1) if same and i < m else 1, "nth": i - same[0] if same and i < m else 0})
    return [o for o in out if o["week"] >= monday(start)]


def step_up(km):
    """The longest run may grow by 10%, or by 1 km when it is short. Never by more than 2 km."""
    return min(max(km * 1.1, km + 1), km + 2)


def away_on(p, day):
    return next((a["mode"] for a in p.get("away") or [] if a["from"] <= day <= a["to"] and a["mode"] != "normal"), None)


def build(p, base, start, lim, weeks=None, tune=None, first_index=0):
    """The plan as {"weeks": [...]}, whatever it turns out to be. `propose` decides whether it is good enough."""
    p, tune = ready(p), tune or {}
    g = p["goal"]
    if g["kind"] == "start":
        return start_plan(p, base, start, lim)
    vol, easy = p["dials"]["volume"], p["easy_pace_secs"]
    k = race_class(g["km"]) if g["kind"] == "race" else None
    r = RACE.get(k) or dict(mult=1.3 if g.get("focus") != "habit" else 1.15, aim=0, long_km=18, long_min=100, extra=0, taper=())
    if g["kind"] == "maintain":
        r = {**r, "long_min": max(100, round((base["longest_km"] or 0) * easy / 60)), "long_km": 30}
    weeks = weeks or {"general": 4, "maintain": 4, "comeback": max(8 - first_index, 2), "recover": max(len(AFTER[race_class(g.get("km") or 10)][1]) - first_index, 1)}.get(g["kind"])
    rows = outline(g, start, weeks)
    hist, usual = {k2: dict(v) for k2, v in base["history"].items()}, None
    ref = {"km": max(base["km"], 6), "minutes": max(base["minutes"], 6 * easy / 60), "hard_min": 0}
    if p.get("peak_long"):  # the runner's own longest run counts more than the usual one for this race
        r = {**r, "long_km": p["peak_long"], "long_min": max(20, p["peak_long"] * easy / 60)}
    if p.get("peak_km") and p["peak_km"] < ref["km"]:
        ref.update(km=p["peak_km"], minutes=ref["minutes"] * p["peak_km"] / ref["km"])
    if g["kind"] == "maintain":
        ref["km"] = g.get("anchor_km") or ref["km"]
    if g["kind"] in ("comeback", "recover") or base.get("back"):
        u = max(g.get("before_km") or 0, base["usual_km"], ref["km"])
        usual = {"km": u, "minutes": round(u * easy / 60)}
    off = None if first_index else g.get("weeks_off") if g["kind"] == "comeback" else base["off_weeks"]
    # Growth: just enough to reach the aim by the end of the build, never more than the dial allows
    cap_long = min(r["long_min"], lim["long_max_min"])
    room = ((min(len(p["days"]), 6) - 1) * min(p.get("max_min") or 90, 90) + cap_long) * 60 / easy
    calmer = (.65 if k == 42 else .85) if g.get("aim") == "finish" else 1  # finishing well needs less than getting faster
    aim = min(max(ref["km"] * (1 + (r["mult"] - 1) * calmer * (1 + .3 * vol)), r["aim"] if vol >= 0 else r.get("need", 0) * 1.05), max(95, ref["km"]), room)
    if p.get("peak_km"):
        aim = p["peak_km"]
    every = 3 if p["level"] in ("starting", "new") or p.get("injury_prone") else 4
    ups = max(1, round(sum(o["cut"] is None and o["phase"] != "Specific" for o in rows) * (every - 1) / every))
    grow = min(max((aim / ref["km"]) ** (1 / ups) - 1, 0), (.03, .045, .06, .075, .09)[4 if p.get("peak_km") else vol + 2])
    if g["kind"] == "maintain" or vol == -2 and g["kind"] == "general":
        grow = 0
    elif g["kind"] == "general" and not p.get("peak_km"):
        grow = {"endurance": .045, "speed": .02, "variety": .025, "habit": .02}[g.get("focus") or "endurance"] * (1 + .35 * vol)
    longest = [base["longest_km"] or 0]
    since, runs, out, cautious = base.get("since_down", 0), 0, [], base["source"] != "data" and g["kind"] not in ("recover", "maintain")
    turn, blocks = {rows[0]["phase"]: rows[0].get("nth", 0)}, k == 42  # which key session is next, and whether race effort goes into the next long run
    injured = g["kind"] == "comeback" and g.get("cause") in ("injury", "illness")
    healing = injured and (g.get("weeks_off") or 0) >= 4
    for i, o in enumerate(rows):
        wk, idx = o["week"], first_index + i
        days = [d for d in p["days"] if away_on(p, add_days(wk, WD.index(d))) != "none"]
        if g["kind"] == "recover":
            days = [d for d in days if add_days(wk, WD.index(d)) > add_days(g["date"], AFTER[race_class(g["km"])][0])] if g.get("date") else days
        calm = any(away_on(p, add_days(wk, WD.index(d))) == "easy" for d in days)
        row = {"week": wk, "phase": o["phase"], "left": o["left"], "race": o["left"] == 0, "down": False}
        km, short, down = ref["km"], False, False
        if not days:
            row["off"] = True
            usual = usual or {"km": ref["km"], "minutes": ref["minutes"]}
            out.append(settle(row, [], hist))
            longest.append(0)
            continue
        due = since >= every - 1
        if g["kind"] == "recover":
            shares = AFTER[race_class(g["km"])][1]
            part = shares[min(idx, len(shares) - 1)]
            km, row["down"], row["usual"] = max(usual["km"] * part, 6), True, usual
            if part == 0:
                out.append(settle({**row, "off": True}, [], hist))
                continue
        elif usual:
            km = way_back(hist, wk, usual, off if i == 0 else None, g)
            if o["cut"] is not None:
                km, short = min(km, usual["km"] * o["cut"]), True
            row["usual"] = usual
            if g["kind"] == "comeback" and idx % 4 == 3 and hist.get(add_days(wk, -7), {}).get("km"):  # a lighter week on the way back too
                km, down = .8 * hist[add_days(wk, -7)]["km"], True
            if healing and idx == len(HEAL):  # the first runs without walking are not longer ones
                km = min(km, (hist.get(add_days(wk, -14)) or {}).get("km") or km)
        elif o["cut"] is not None:
            km, short = ref["km"] * o["cut"], True
        elif due and len(rows) > 1 and not (o["left"] and o["left"] == len(r["taper"])) and i + first_index > 0:
            km, short, down = ref["km"] * (1 - (lim["down_week_min"] + 2.5) / 100), True, True
        elif i or first_index:
            if cautious and i < 2:
                pass
            elif ref["km"] < lim["low_km"] and grow:
                km = ref["km"] + (8 + 2 * vol) * 60 / easy
            elif o["phase"] != "Specific":
                km = min(ref["km"] * (1 + grow), max(aim, ref["km"]))
        if len(days) < len(p["days"]) and not usual:
            km, down = km * len(days) / len(p["days"]), True
            usual_next = {"km": ref["km"], "minutes": ref["minutes"]} if len(days) / len(p["days"]) < .8 else None
        else:
            usual_next = None
        if calm and not usual and o["cut"] is None:  # a busy week is a lighter week, never a longer one
            km, short, down = min(km, ref["km"] * .775), True, True
        races = [x for x in g.get("tuneups") or [] if wk <= x["date"] <= add_days(wk, 6)]
        if races and not usual and o["cut"] is None:
            km, down, usual_next = ref["km"] * .75, True, {"km": ref["km"], "minutes": ref["minutes"]}
        if tune.get("km") and i < len(tune["km"]) and tune["km"][i]:
            km = tune["km"][i]
        if own := target(p, wk, hist):  # the runner's own number beats the plan's and the brain's
            km = own["km"]
        gentle = g["kind"] == "recover" or calm or cautious and idx < 2 or bool(usual) and (km < .75 * usual["km"] or i < (1 if base["off_weeks"] < 2 and g["kind"] != "comeback" else 2)) or injured and idx < 9
        back = max(longest[-4:]) or max(longest) * .6 or km * (SHARE[3] if km < 25 else SHARE[4])
        want_km, fit, tried = km, (.72, .8) if down and len(days) == len(p["days"]) else (.95, 1.05) if g["kind"] == "maintain" and not usual else (.94, 9), None
        per = ref["km"] if fit[0] == .72 else km
        if usual and down:
            fit, per = (.94, 9), km
        big = max([w["long_min"] for w in out[-3:]] or [0]) >= VERY_LONG
        rest_long = k == 42 and big and (out[-1]["long_min"] >= VERY_LONG or o["left"] == len(r["taper"]) + 1)  # very long runs need two weeks to sink in, and the last one is three weeks before the race
        if own:
            rest_long = False
        if rest_long and not short:
            km = want_km = .92 * km
            gentle = gentle or g.get("aim") == "finish"
        nth = turn.get(o["phase"], 0) if g["kind"] == "race" else idx
        if healing and idx < len(HEAL):  # tendons first: walk breaks before running without them
            on = layout(tuple(days), p["long_day"] if p["long_day"] in days else days[-1], 3 if usual and usual["km"] >= 15 else 2, 0)[0]
            most, run, walk = HEAL[idx]
            for reps, mins in [(x, run) for x in range(most, 1, -1)] + [(2, x) for x in range(run - 1, 2, -1)]:  # fewer repeats first, then shorter ones
                sess = [plan.make(p, lim, add_days(wk, d), "runwalk", 0, reps, mins, walk) for d in on]
                if sess[0]["minutes"] <= (p.get("max_min") or 999) and not any(x["level"] == "block" for x in rules.week_flags(wk, sess, hist, lim, row.get("usual"))) and not spike(sess, back if longest[-1] or max(longest) else 0):
                    break
            out.append(settle({**row, "down": idx == len(HEAL) - 1}, sess, hist))
            longest.append(max(s["km"] for s in sess))
            runs = max(runs, len(sess))
            continue
        for f in (1, .97, 1.03, .94, 1.06, .91, 1.09, .88, 1.12, .85, .8, .75, .7, .62, .55) if not (tune.get("km") or own) else (1, .97, 1.03, .94) if own else (1,):
            km = want_km * f
            mins = km * easy / 60
            most = min(p.get("max_min") or 999, step_up(back) * easy / 60 * .9) if back else p.get("max_min")
            hard, at = ([], None) if gentle else pick_hard({**p, "max_min": most}, o["phase"], nth + (1 if short and o["cut"] is None else 0), o["at"], mins, km, tune, short, blocks and not rest_long)
            if o["left"] == 0:  # race week: just enough to stay sharp
                hard = [(q[0], 1, 10, 0, (15, 10)) if q[0] in ("tempo", "mp", "hm") else (q[0], 5 if q[0] in FREE else 4, 1 if q[0] in FREE else 2, 2, (15, 10)) for q in hard[:1]]
            work = sum(q[1] * q[2] for q in hard) + (at[1] * at[2] if at else 0)
            if not (short or tune.get("km") or own or usual) and work > ref["hard_min"] * 1.1 + 5 and km > ref["km"] * 1.02:
                km = ref["km"] * 1.02  # raise volume or intensity in a week, not both
                mins = km * easy / 60
            n = max(next(x for m, x in RUNS if mins >= m), min(runs or base.get("runs") or 0, 6), 3 if len(days) == 3 and mins >= 60 else 0)
            if g["kind"] == "maintain":  # as few runs as fit
                n = next((x for x in range(3 if mins > 110 else 2, 7) if (x - 1) * min(p.get("max_min") or 60, 60) >= mins * (1 - SHARE[x])), 6)
            if p.get("max_min") and mins * (1 - SHARE[min(n, 6)]) > (n - 1) * p["max_min"]:
                n = min(len(days), 6)
            n = min(n, len(days), 6, 3 if g["kind"] == "comeback" and idx < (6 if injured else 3) else 6)
            share = min(SHARE[n] + r["extra"] * (1 if o["phase"] in ("Build", "Specific") else .6), .5 if n > 2 else .55)
            if k == 42 and not short and not rest_long and share * km * easy / 60 > 120:
                share = min(share + .07, .57)  # every other week, so this one can be a bigger part of its week
            long_km = min(share * km, r["long_km"], step_up(back)) if not (short and o["cut"] is None) else min(share * km, back * .8)
            if o["left"] == 1 and k == 42 or o["left"] == 0:
                long_km = min(long_km, back * .5, 12)
            elif o["left"] == 1 and k in (10, 21):  # the long run costs the most, so it tapers the most
                long_km = min(long_km, back * (.6 if k == 21 else .75))
            elif rest_long:
                long_km = min(long_km, .75 * max(w["long_km"] for w in out[-3:]))
            elif k == 21 and not short and (o["phase"] == "Specific" and not at or len(out) > 1 and min(w["long_min"] for w in out[-2:]) >= 110):
                long_km *= .85  # two long ones, then a shorter one
            long_min = max(20, min(5 * int(long_km * easy / 300 + .4), 5 * (cap_long // 5)))
            if own and own.get("long"):
                long_min = max(20, 5 * round(own["long"] * easy / 300))
            if calm:
                long_min = min(long_min, 60)
            lively = not (g["kind"] == "recover" and i < len(rows) - 1) and p["level"] != "starting" and (idx >= 1 or base["source"] == "data") and (len(hard) + bool(at) < 2 or n >= 5) and not (usual and km < .7 * usual["km"]) and not (injured and idx < 8) and not rest_long
            for trim in (.95, .75, .55, .35):  # short days can make the week smaller than its target, and then the hard part has to shrink with it
                sess = fill_week({**p, "max_min": min(p.get("max_min") or 60, 60)} if rest_long and gentle else p, lim, wk, km, long_min, hard, at, n, days, o["phase"], lively and not down, tune.get("hard_days") if not short else None, plain=g["kind"] == "recover" or g["kind"] == "comeback" and idx < (5 if injured else 3), trim=trim, midweek=bool(k and k >= 21 and not down))
                if tune.get("km") or easy_enough(p, sess, o["phase"]):
                    break
            for t in races:
                sess = add_race(p, lim, sess, t["date"], t["km"], t.get("name"), False)
            if row["race"]:
                sess = add_race(p, lim, sess, g["date"], g["km"], g.get("name"), True)
            tot = rules.week_totals([s for s in sess if not s.get("main")])
            broken = any(x["level"] == "block" or x["key"] in ("week_km", "week_minutes") for x in rules.week_flags(wk, sess, hist, lim, row.get("usual"))) or bool(spike(sess, back))
            miss = max(fit[0] * per - tot["km"], tot["km"] - fit[1] * per, 0)
            if own:  # their number, as close as whole sessions get
                broken, miss = False, round(abs(tot["km"] - own["km"]), 1)
            if not tried or (broken, miss) < tried[:2]:
                tried = (broken, miss, sess)
            if not broken and not miss or f < .9 and not tried[0]:
                break
        sess = tried[2]
        if not short:
            turn[o["phase"]] = nth + 1
            blocks = o["phase"] != "Specific" and k == 42 or not any((s.get("shape") or {}).get("at") for s in sess) or k == 42 and max(s["minutes"] for s in sess) >= VERY_LONG  # very long runs alternate already
        row.update(down=down or row["down"])
        out.append(settle(row, sess, hist))
        tot = hist[wk]
        longest.append(max([s["km"] for s in sess if s["kind"] in RUN_KINDS and not s.get("main")] or [0]))
        since = 0 if down else since + 1
        if usual:
            if g["kind"] != "recover" and tot["km"] >= .93 * usual["km"]:
                usual, ref = None, {**tot, "km": max(tot["km"], .97 * usual["km"])} if g["kind"] != "comeback" else tot
        elif not down and o["cut"] is None and not calm and not (rest_long and tot["km"] < ref["km"]):
            ref = {**tot, "km": ref["km"] if g["kind"] == "maintain" else min(tot["km"], max(aim, ref["km"]))}
        if calm and tot["km"] < .72 * ref["km"]:  # a very light busy week: the way back is judged from the weeks before it
            usual_next = {"km": ref["km"], "minutes": ref["minutes"]}
        usual = usual or usual_next
        runs = max(runs, rules.week_totals(sess)["runs"]) if not down and o["cut"] is None else runs
    return {"weeks": out, "goal": g, "start": rows[0]["week"], "base": {x: base[x] for x in ("km", "said_km", "source", "longest_km", "usual_km")}}


def way_back(hist, wk, usual, off, g):
    """Weekly km after time off: a share of what was usual, then steps of about a fifth of it, then normal steps."""
    u, last, before = usual["km"], *((hist.get(add_days(wk, -7 * i)) or {}).get("km") or 0 for i in (1, 2))
    if last and .7 * before <= last <= .85 * before:  # last week was a planned lighter one
        last = before
    zeros = off or 0 if last else off or next((i for i in range(12) if ((hist.get(add_days(wk, -7 * (i + 1))) or {}).get("km") or 0) >= .35 * u), 12)
    top = rules.back_top(hist, wk, u)
    if zeros:
        km = max(BACK.get(zeros, .4 if zeros <= 8 else .33) * (.8 if g.get("cause") in ("injury", "illness") else 1) * u, 5)
        return min(km, .97 * top) if top else km
    if g.get("cause") in ("injury", "illness") and top:
        top = min(top, (last + max(.1 * u, 1.5)) / .95)  # smaller steps after an injury or illness
    return min(.95 * top if top else last * 1.09, u)


def settle(row, sess, hist):
    tot = rules.week_totals([s for s in sess if not s.get("main")])
    hist[row["week"]] = {k: tot[k] for k in ("km", "minutes", "hard_min")}
    runs = [s for s in sess if s["kind"] in RUN_KINDS and not s.get("main")]
    top = max(runs, key=lambda s: s["minutes"], default=None)
    return {**row, "km": round(tot["km"], 1), "minutes": tot["minutes"], "runs": tot["runs"], "long_km": top["km"] if top else 0, "long_min": top["minutes"] if top else 0, "sessions": sess}


def spike(sess, longest):
    """A single run far past the longest of the last month is the clearest warning sign that we know of."""
    return next((s for s in sess if s["kind"] in RUN_KINDS and s["kind"] != "race" and longest and s["km"] > step_up(longest) + .6), None)


# ---------------------------------------------------------------- run-walk
def start_plan(p, base, start, lim):
    """From nothing to a first 5K: minutes, never pace or heart rate, with a rest day between runs whenever the days allow it."""
    g, vol, diff = p["goal"], p["dials"]["volume"], p["dials"]["difficulty"]
    can = g.get("can_run") or 0
    first = g["stage"] if g.get("stage") is not None else next(s for m, s in FIRST_STAGE if can >= m)
    stages = list(range(first, len(STAGES)))
    if diff < 0:  # gentler: stay longer on the steps that are hardest
        stages = sorted(stages + [x for x in stages if x in ((3, 5, 7) if diff == -1 else (0, 1, 3, 4, 5, 6, 7))])
    elif diff > 0 and len(stages) > 7:
        stages = [x for x in stages if x not in ((2,) if diff == 1 else (2, 8))]
    if g.get("date"):
        n = (D(monday(g["date"])) - D(monday(start))).days // 7
        while len(stages) < n:  # time to spare: repeat weeks from the back, so the running stays fresh
            for x in reversed(sorted(set(stages))):
                if len(stages) < n:
                    stages.append(x)
        stages = sorted(stages)[:n]
    else:
        n = len(stages)
    want = min(3, len(p["days"])) if vol > -2 else 2
    spots = [c for k in range(want, 1, -1) for c in combinations([WD.index(d) for d in p["days"]], k) if all(far(a, b) > 1 for a, b in combinations(c, 2))]
    days = max(spots, key=lambda c: (len(c), sorted((b - a) % 7 for a, b in zip(c, c[1:] + c[:1])), WD.index(p["long_day"]) in c)) if spots else [WD.index(d) for d in p["days"]][:2]
    last = WD.index(p["long_day"]) if WD.index(p["long_day"]) in days else days[-1]
    out, hist, wk = [], {}, monday(start)  # counted from zero: these are mostly walking minutes
    for i in range(n + 1):
        week = add_days(wk, 7 * i)
        gone = [d for d in days if away_on(p, add_days(week, d)) == "none"]
        s = STAGES[stages[min(i, n - 1)]] if stages else STAGES[0]
        sess = []
        for d in days:
            if d in gone:
                continue
            reps, run, walk = s
            while p.get("max_min") and 10 + reps * (run + walk) > p["max_min"] and reps > min(s[0], 2) and d != last:
                reps -= 1
            if p.get("max_min") and reps > 1 and 10 + reps * (run + walk) > p["max_min"] and d != last:
                run = (p["max_min"] - 10) // reps - walk  # shorter repeats, never one without a walking break
            if reps == 1 and d == last:
                run += {28: 3, 30: 5}.get(run, 0)  # one run closer to 5 km before the day itself
            if p.get("max_min") and reps == 1 and 10 + run > p["max_min"] and d != last:
                run = max(p["max_min"] - 10, 10)
            sess.append(plan.make(p, lim, add_days(week, d), "runwalk", 0, reps, run, walk))
        if i == n:  # the week of the first 5K: short runs, then the day itself
            day = g.get("date") or add_days(week, last)
            sess = [x for x in sess if x["date"] < add_days(day, -1)][:2]
            sess = [plan.make(p, lim, x["date"], "runwalk", 0, 1, min(20, max((p.get("max_min") or 30) - 10, 10)), 0) if stages and STAGES[stages[-1]][0] == 1 else x for x in sess]
            mins = round(5 * p["easy_pace_secs"] / 60)
            race = plan.make(p, lim, day, "race", mins, km=5, note="Your first 5K. Walk whenever you want to: it still counts.")
            sess.append({**race, "title": g.get("name") or "Your first 5K", "main": True, "cues": ["Walk for 5 minutes first.", "Start slower than feels necessary.", "Walk breaks are fine, for example a minute at every kilometre."], "intent": "Your first 5K. Start slower than you think, and walk whenever you want to: it still counts.", "feel": "Relaxed at the start, proud at the end."})
        out.append(settle({"week": week, "phase": "Run-walk" if s[0] > 1 else "Running", "left": n - i, "race": i == n, "down": False, "stage": stages[min(i, n - 1)] if stages else 0}, sess, hist))
    return {"weeks": out, "goal": g, "start": out[0]["week"], "base": {x: base[x] for x in ("km", "said_km", "source", "longest_km", "usual_km")}}


# ---------------------------------------------------------------- the judge
def easy_part(sessions):
    """% of the week that is easy, or None when there is too little to say."""
    mins = sum(s["minutes"] for s in sessions if s["kind"] in RUN_KINDS and s["kind"] != "race")
    work = sum(workout.work_min(s.get("steps") or []) for s in sessions if s["kind"] != "race")
    return 100 * (1 - work / mins) if mins >= 60 and work > 5 else None


def easy_enough(p, sessions, phase):
    if any(x.get("main") for x in sessions):  # race week is too short for percentages: a quarter of an hour of faster running at most
        return sum(workout.work_min(x.get("steps") or []) for x in sessions if x["kind"] != "race") <= 15
    part = easy_part(sessions)
    return part is None or part >= (easy_floor(p, phase) if phase else 80) - 1


def week_rules(p, lim, sessions, longest=None, phase=None, strict=False):
    """What a goal plan must respect beyond the load rules. `strict` adds the runner's own days and time."""
    p, out = ready(p), []
    runs = [s for s in sessions if s["kind"] in RUN_KINDS and s.get("status") not in ("dropped", "missed")]
    train = [s for s in runs if s["kind"] != "race"]
    hard, top = [s for s in runs if is_hard(s) and not s.get("main")], most_hard(p)
    if len(hard) > max(top, sum(s["kind"] == "race" for s in hard)):
        out.append(flag("too_many_hard", "block", "Too many hard days", f"{len(hard)} hard session{'s' if len(hard) != 1 else ''} in one week, and {'none fit' if not top else f'{top} is the most'} for you right now."))
    if over := next((s for s in train if s["minutes"] > lim["long_max_min"] + 1), None):
        out.append(flag("too_long", "block", "Too long on your feet", f"{over['title']} on {day_name(over['date'])} goes past {hm(lim['long_max_min'])}."))
    if longest and (s := spike(train, longest)):
        out.append(flag("long_spike", "block", "One run is a big jump", f"{s['title']} is {s['km']:g} km, and your longest run in the last month is {longest:g} km. One step is 10%, or 1 km for short runs."))
    if not easy_enough(p, sessions, phase):
        out.append(flag("easy_time", "block", "Not enough easy running", f"{easy_part(train):.0f}% of the week is easy, and it should be {easy_floor(p, phase) if phase else 80}% or more."))
    if p["goal"]["kind"] == "start" and any(s.get("target") != "effort" or s.get("hr_cap") for s in train):
        out.append(flag("beginner", "block", "Not for a first plan", "A run-walk plan goes by time and feel only."))
    if p["goal"]["kind"] == "start" and phase == "Run-walk" and len(train) == len(runs) and (s := next((s for s in train if s["kind"] != "runwalk" or (s.get("shape") or {}).get("reps") == 1), None)):
        out.append(flag("beginner_run", "block", "Too much running in one go", f"{s['title']} on {day_name(s['date'])} has no walking breaks, and you're still at the run-walk stage."))
    if strict:
        if s := next((s for s in train if WD[D(s["date"]).weekday()] not in p["days"]), None):
            out.append(flag("wrong_day", "block", "Not one of your days", f"{s['title']} is on {day_name(s['date'])}."))
        by_day = max(train, key=lambda s: s["minutes"], default=None)
        if p.get("max_min") and (s := next((s for s in train if s is not by_day and s["minutes"] > p["max_min"] + 1), None)):
            out.append(flag("no_time", "block", "Longer than you have", f"{s['title']} on {day_name(s['date'])} is longer than your {p['max_min']} min."))
    return out


def check(p, built, base, lim):
    """Every rule, on every week, from scratch. Returns the flags that forbid the plan. Empty means that the runner may see it."""
    p, bad, prev, mine = ready(p), [], [], False
    fresh = p["goal"]["kind"] == "start"
    hist, longest = {} if fresh else {k: dict(v) for k, v in base["history"].items()}, [0 if fresh else base["longest_km"] or 0]
    anchor = p["goal"].get("anchor_km") or base["km"]
    for row in built["weeks"]:
        s = row["sessions"]
        if s:
            flags = rules.week_flags(row["week"], s, hist, lim, row.get("usual")) + rules.structure_flags(prev + s)
            flags += week_rules(p, lim, s, max(longest[-4:]) or max(longest) * .6 or None, row["phase"], strict=True)
            if p["goal"]["kind"] == "maintain" and not row["down"] and not row.get("usual") and not .9 * anchor - .05 <= row["km"] <= 1.1 * anchor + .05:
                flags.append(flag("drift", "block", "Not maintenance", f"{row['km']:g} km, and your level is {anchor:g} km."))
            top_min = max([x["minutes"] for x in s if x["kind"] in RUN_KINDS and x["kind"] != "race"] or [0])
            if top_min >= VERY_LONG + 5 and max([x["minutes"] for x in prev if x["kind"] in RUN_KINDS and x["kind"] != "race"] or [0]) >= VERY_LONG + 5:
                flags.append(flag("long_twice", "block", "Two very long runs in a row", f"{top_min:g} min, one week after another run of more than {hm(VERY_LONG)}. The body needs about two weeks for one of these."))
            set_now = bool(target(p, row["week"], hist))
            if set_now or mine:  # they set this week themselves and saw the risk. The week after it only has to come down
                flags = [f for f in flags if f["key"] not in (OWNED if set_now else {"long_twice"})]
            mine = set_now
            bad += [{**f, "week": row["week"]} for f in flags if f["level"] == "block"]
        settle({"week": row["week"]}, s, hist)
        longest.append(max([x["km"] for x in s if x["kind"] in RUN_KINDS and not x.get("main")] or [0]))
        prev = s
    return bad


# ---------------------------------------------------------------- what to expect on race day
def race_range(p, km, base_km, weeks_left=0):
    """An honest range, what it is based on and how sure it is. None when there is nothing real to go on."""
    best, thr, known = p.get("best"), p.get("threshold_pace_secs"), p.get("pace_from") != "estimated" and p.get("easy_pace_secs")
    if best and best.get("secs"):
        d, t, spread, basis = best["km"], best["secs"], .02, f"your {race_name(best['km'])} in {clock(best['secs'])}"
    elif thr:
        d, t, spread, basis = 3600 / thr, 3600, .03, f"your threshold pace of {pace(thr, 1)} per km"
    elif known:
        thr = known * .8
        slow = 1 if km < 30 else 1.04 if base_km >= 45 else 1.1  # an easy pace says little about 42 km, and it flatters
        d, t, spread, basis = 3600 / thr, 3600 * slow, .08, f"your usual pace of {pace(known, 1)} per km"
    else:
        return None
    power = 1.06 if km < 30 else 1.07 if base_km >= 70 else 1.10 if base_km >= 45 else 1.14  # long races fall further behind on less training
    mid, far_off = t * (km / d) ** power, max(km / d, d / km)
    spread += .015 * (far_off > 1.6) + .02 * (far_off > 2.5) + .02 * (far_off > 4.5)
    gain = min(.001 * weeks_left, .02)
    lo, hi = mid * (1 - .6 * spread - gain), mid * (1 + spread)  # races go worse than the formula more often than better
    sure = "fairly sure" if spread <= .025 else "a rough guide" if spread <= .06 else "a first guess"
    return {"low": round(lo), "high": round(hi), "text": f"{clock(lo)} to {clock(hi)}", "basis": basis, "sure": sure}


def clock(secs):
    """A race time the way runners say it: 24:30, 52:00, 3:58."""
    if secs < 3600:
        s = 10 * round(secs / 10) if secs < 2400 else 30 * round(secs / 30)
        return f"{s // 60}:{s % 60:02d}"
    m = round(secs / 60)
    return f"{m // 60}:{m % 60:02d} h"


# ---------------------------------------------------------------- yes, or an honest no
def fits(p, built):
    """Does the plan get this runner ready? Returns the reason it doesn't, or None."""
    g, r, e = p["goal"], RACE[race_class(p["goal"]["km"])], p["easy_pace_secs"]
    normal = [w for w in built["weeks"] if w["left"] is not None and w["left"] >= len(r["taper"])] or built["weeks"][:1]
    peak, long_km, long_min = max(w["km"] for w in normal), max(w["long_km"] for w in normal), max(w["long_min"] for w in normal)
    weeks = built["weeks"][0]["left"]
    ready_long = max(long_km, p.get("_longest") or 0) >= r["long_need"] * .97 or long_min >= .88 * r["long_min"]
    if peak < r["need"] * .97 or not ready_long:
        far = f"a long run near {r['long_need']:g} km{' or 2 h 40' if r['long_need'] > 20 else ''}"
        return (f"In {weeks} weeks I can safely get you to about {peak:.0f} km a week with a longest run of {long_km:.0f} km. "
                + (f"A {r['name']} needs about {r['need']} km a week and {far} to go well." if peak < r["need"] * .97 else f"That's enough running in a week, but a {r['name']} also needs {far} to go well."))


def propose(p, base, start, lim, tune=None, options=True, first_index=0, new=None):
    """Build, judge, and answer honestly: {"ok": True, plan} or {"ok": False, "why", "risk", "better", "other", "can"}.

    `can`: the runner may go ahead anyway. Their yes is `goal["anyway"]`, which only the start screen sets. It skips the advice about
    being ready in time. The plan itself still has to pass every check. `new` asks for that advice on a plan that begins midway.
    """
    p, asked = ready(p), p
    g, new = p["goal"], not first_index if new is None else new
    sure = bool(g.get("anyway"))

    def no(why, target=False, risk="unready"):
        can = options and not sure and propose({**asked, "goal": {**asked["goal"], "anyway": True}}, base, start, lim, options=False, first_index=first_index, new=new)["ok"]
        return {"ok": False, "why": why, "goal": g, "target": target, "can": bool(can), "risk": rules.RISK[risk] if can else None, **(alternatives(p, base, start, lim, target) if options else {})}
    if g["kind"] == "maintain" and p.get("peak_km"):
        g = p["goal"] = {**g, "anchor_km": p["peak_km"]}
    if g["kind"] == "race":
        weeks = (D(monday(g["date"])) - D(monday(start))).days // 7
        if base["km"] < 5 and (g.get("can_run") or 0) < 20:
            if race_class(g["km"]) > 5:
                return no(f"You're starting from very little running, and a {race_name(g['km'])} is a big first step. A first 5K comes first, and it's a goal of its own.")
            g = {**g, "kind": "start"}
            p = {**p, "goal": g}
        elif weeks < 2 and new and not (sure and weeks >= 0):
            return no(f"The race is {'this week' if weeks < 1 else 'next week'}. Training can't change much now, and extra work would only tire you.", risk="late")
    if g["kind"] in ("general", "maintain", "comeback") and max(base["km"], g.get("before_km") or 0 if (g.get("weeks_off") or 0) < 9 else 0) < 5 and (g.get("can_run") or 0) < 20:
        g = {"kind": "start", "km": 5, "can_run": g.get("can_run") or 0, **{k: g[k] for k in ("since",) if g.get(k)}}  # nothing to build on yet: run-walk first
        p = {**p, "goal": g}
    if g["kind"] == "start":
        p.update(level="starting", easy_pace_secs=max(p["easy_pace_secs"], 450))
        if base["km"] >= 5:
            g = p["goal"] = {**g, "can_run": max(g.get("can_run") or 0, 10 if g.get("stage") is None else 0)}
        if g.get("date") and (weeks := (D(monday(g["date"])) - D(monday(start))).days // 7) + (g.get("stage") or 0) < 6 and (g.get("can_run") or 0) < 20:
            return no(f"{'One week' if weeks == 1 else f'{weeks} weeks'} is too short to go from walking to a 5K without risking an injury. It usually takes 9 to 12.")
        if p.get("max_min") and p["max_min"] < 25:
            return no("A run-walk session needs about 30 minutes, with the warm-up walk. Could you find that three times a week?")
    p["_longest"] = base["longest_km"]
    built = build(p, base, start, lim, tune=tune, first_index=first_index)
    if p.pop("peak_sure", None) and short_of(p, built):
        p["targets"] = {**(p.get("targets") or {}), **steep(p, built, base)}
        built = build(p, base, start, lim, tune=tune, first_index=first_index)
    if not options and not sure and new and g["kind"] == "race" and fits(p, built):
        return {"ok": False, "why": "", "goal": g}
    bad = check(p, built, base, lim)
    if bad:
        if g["kind"] == "maintain" and bad[0]["key"] == "drift" and not tune:
            fit = min(w["km"] for w in built["weeks"] if not w["down"])
            return {"ok": False, "goal": g, "why": f"Your level is about {g.get('anchor_km') or base['km']:g} km a week, and that doesn't fit into {len(p['days'])} days{" of " + str(p["max_min"]) + " minutes" if p.get("max_min") else ""} without very long runs.",
                    "better": {"field": "days", "label": "Add a running day", "why": "One more day keeps every run a normal length."}, "other": {"goal": {**g, "anchor_km": round(fit)}, "label": f"Hold about {fit:.0f} km instead", "why": "A little less, and most of your fitness stays."}}
        if options and not tune:
            return no(f"I couldn't make this one safe. {bad[0]['title']}: {bad[0]['evidence']}")
        return {"ok": False, "why": f"{bad[0]['title']}: {bad[0]['evidence']}", "flags": bad, "goal": g}
    rng = None
    if g["kind"] == "race":
        if new and not sure and not p.get("peak_km") and (why := fits(p, built)):
            lower = p["dials"]["volume"] < 0 and not fits(p, build({**p, "dials": {**p["dials"], "volume": 0}}, base, start, lim))
            return {"ok": False, "dial": True, "goal": g, "why": "That's less running than this race needs. Turn the volume dial up a step."} if lower else no(why)
        peak = max(w["km"] for w in built["weeks"])
        rng = race_range(p, g["km"], peak, built["weeks"][0]["left"])
        if g.get("secs") and rng and new and not sure and g["secs"] < rng["low"] * .98:
            return no(f"{clock(g['secs'])} is faster than I can honestly plan for by then. Based on {rng['basis']}, I'd expect {rng['text']}, and that already counts on you getting fitter.", True, "too_fast")
    built.update(ok=True, range=rng, short=short_of(p, built), profile={k: v for k, v in p.items() if not k.startswith("_")})
    built["why"] = reasons(p, built, base)
    return built


def short_of(p, built):
    """What the runner asked for and what the plan reaches, when those differ."""
    top, long = max(w["km"] for w in built["weeks"]), max(w["long_km"] for w in built["weeks"])
    out = {k: (want, got) for k, want, got in (("km", p.get("peak_km"), top), ("long", p.get("peak_long"), long)) if want and got < .95 * want}
    return out or None


def joined_at(g, start):
    """(first week, weeks behind them) for somebody who joins a plan of the usual length in the middle."""
    since = min(start, add_days(monday(g["date"]), -7 * (RACE[race_class(g["km"])]["usual"][1] - 2)))
    return since, (D(start) - D(since)).days // 7


def alternatives(p, base, start, lim, target):
    """One better option and one alternative, both really built and checked first."""
    g, found = p["goal"], []

    def works(goal, **more):
        index = 0
        if goal.get("trained") and goal["kind"] == "race":  # judged the way it will be built after a tap
            since, index = joined_at(goal, start)
            goal = {**goal, "since": since}
        return propose({**p, "goal": goal, "dials": {"volume": 0, "difficulty": 0}, "peak_km": None, "peak_long": None, **more}, base, start, lim, options=False, first_index=index, new=True)["ok"]
    plain = {k: v for k, v in g.items() if k not in ("secs", "tuneups", "anyway")}
    if target:
        rng = race_range(p, g["km"], base["km"] * 1.4, max(0, (D(g["date"]) - D(start)).days // 7))
        soft = {**g, "secs": round((.75 * rng["low"] + .25 * rng["high"]) / 60) * 60}
        found.append({"goal": soft, "label": f"Same race, aiming for {clock(soft['secs'])}", "why": "Still ambitious, and your running supports it."})
        found.append({"goal": {**plain, "aim": "finish"}, "label": "Same race, no time goal", "why": "Train well, then race by feel on the day."})
        return {"better": found[0], "other": found[1]}
    when = g.get("date") or add_days(start, 70)
    if g["kind"] == "race" and base["km"] >= 5:
        for km in (21.1, 10, 5):
            if km < g["km"] * .8 and works(goal := {**plain, "km": km, "name": "", "aim": "finish"}):
                found.append({"goal": goal, "label": f"A {race_name(km)} around {long_name(when)}", "why": "You can be properly ready for this one, and it's a good step towards the longer race."})
                break
    if g["kind"] == "race" and race_class(g["km"]) > 5 and base["km"] < 5 or g["kind"] == "start":
        goal = {"kind": "start", "km": 5, "can_run": g.get("can_run") or 0, **({"since": g["since"]} if g.get("since") else {})}
        found.append({"goal": goal, "label": "A first 5K, at your own pace", "why": "About 11 weeks of run-walk, three times a week. Then we look at the next step."})
    if g["kind"] == "race" and base["km"] >= 5:
        n0 = max(2, (D(monday(when)) - D(monday(start))).days // 7)
        quickest = int(log(max(RACE[race_class(g["km"])]["need"] / base["km"], 1)) / log(1.09))  # nothing sooner can work, so don't try it
        for n in range(max(n0 + 1, quickest), n0 + 40):
            day = add_days(when, 7 * (n - n0))
            if works(goal := {**plain, "date": day, "name": "", **({"aim": "finish"} if g.get("secs") else {})}):
                found.append({"goal": goal, "label": f"The {race_name(g['km'])} later, from about {long_name(day)}", "why": f"That gives you {n} weeks to build up to it safely." + (" We talk about a time once we've seen your training." if g.get("secs") else "")})
                break
    found.append({"goal": {"kind": "general", "focus": "endurance"} if base["km"] >= 5 else {"kind": "start", "km": 5, "can_run": g.get("can_run") or 0}, "label": "Keep building, no race for now" if base["km"] >= 5 else "Run-walk, no date", "why": "Four weeks at a time, until a race makes sense."})
    return {"better": found[0], "other": found[1] if len(found) > 1 else None}


# ---------------------------------------------------------------- saying why
def goal_line(g):
    """The goal in one line, for the runner to confirm."""
    k = g["kind"]
    if k == "race":
        when = f" on {long_name(g['date'])}" if g.get("date") else ""
        aim = f", in {clock(g['secs'])}" if g.get("secs") else ", to finish well" if g.get("aim") == "finish" else ", to get faster" if g.get("aim") == "faster" else ""
        return f"{g['name'] + ', a ' if g.get('name') else 'A '}{race_name(g['km'])}{when}{aim}"
    return {"start": "Start running, up to a first 5K" + (f" on {long_name(g['date'])}" if g.get("date") else ""), "general": f"Get fitter without a race, with a focus on {FOCUS[g.get('focus') or 'endurance']}",
            "maintain": "Keep the fitness you have" + (f" until {long_name(g['until'])}" if g.get("until") else ""), "comeback": "Come back after a break", "recover": f"Recover from your {race_name(g['km'])}" if g.get("km") else "Recover from your race"}[k]


KEY = {5: "short, quick work decides a 5K", 10: "a 10K rewards a strong threshold and time at 10K effort", 21: "a half marathon rewards staying strong at a steady effort", 42: "a marathon rewards weekly volume, long runs and practised fueling"}


def reasons(p, built, base):
    """Why the plan has this shape, in plain sentences."""
    g, ws, out = p["goal"], built["weeks"], []
    if g.get("anyway"):
        out.append("You chose to go ahead with this goal, and I'm with you. The plan still grows in steps your body can take, and it won't feel complete on race day. So start slower than you want to, and stop when something hurts.")
    if g.get("trained"):
        out.append(f"You're already in training, so this picks up where you are and starts with {({'Base': 'base', 'Build': 'building', 'Specific': 'race-specific', 'Taper': 'taper'})[ws[0]['phase']]} weeks.")
    if set(p.get("targets") or {}) & {w["week"] for w in ws}:
        out.append("Some weeks are bigger than I'd plan, because you set them yourself.")
    normal = [w for w in ws if not w["down"] and w["sessions"] and not (w["phase"] == "Taper")] or ws
    top, first = max(normal, key=lambda w: w["km"]), next((w for w in ws if w["sessions"]), ws[0])
    said, km = base.get("said_km"), base["km"]
    if g["kind"] == "start":
        s = first["sessions"][0]["shape"]
        n = len(first["sessions"])
        out.append(f"You start with {s['reps']} short runs of {s['work_min']:g} min with walking in between." if s["reps"] > 1 else f"You start with {s['work_min']:g} min of easy running.")
        out.append(f"Each week the running gets a little longer and the walking shorter, until you can run 30 minutes and then a first 5K. {'Three' if n == 3 else 'Two'} runs a week, with a rest day in between, because your joints adapt more slowly than your lungs.")
        out.append("Nothing here is hard on purpose, and there is no such thing as too slow. You go by time and by how it feels, so you don't need a watch. A phone timer is enough. If a week feels like too much, we repeat it.")
        return out
    if g["kind"] == "comeback" and g.get("cause") == "injury":
        out.append(("You begin with walk breaks. " if (g.get("weeks_off") or 0) >= 4 else "") + "If the old spot hurts during a run or the next morning, stop, take two days off, and tell me. Then we repeat the last week that felt fine. If it comes back, see your physio or doctor.")
    if base["source"] == "data":
        if said and abs(said - km) > max(3, .15 * km):
            out.append(f"You said about {said:g} km a week, and your runs show {km:g} km over the last 4 weeks. I start from {km:g} km, because that's what your legs are used to. If they're ready for more, the plan gets there soon enough.")
        elif g["kind"] == "comeback" or first.get("usual"):
            out.append(f"{'You usually run' if g['kind'] == 'recover' else 'Before the break you ran'} about {(first.get('usual') or {}).get('km', base['usual_km']):.0f} km a week. The first {'running ' if g['kind'] == 'recover' else ''}week is {first['km']:.0f} km, and it builds back from there.")
        else:
            out.append(f"Your recent level is about {km:g} km a week, so that's where this starts." + (" The first week is lighter on purpose, because you've had three full weeks in a row." if first["down"] and base["since_down"] >= 3 else ""))
    elif g["kind"] == "comeback":
        out.append(f"You ran about {g.get('before_km') or km:g} km a week before the break. The first week is {first['km']:.0f} km. Fitness comes back faster than your tendons do, so the first weeks feel too easy on purpose.")
    elif g["kind"] != "recover":
        out.append(f"I can't see your runs yet, so I start a little under the {said or km:g} km a week you told me. After two weeks I'll adjust it to what I see.")
    if g["kind"] == "race":
        k = race_class(g["km"])
        names = [n for n in dict.fromkeys(w["phase"] for w in ws)]
        count = lambda n: sum(w["phase"] == n for w in ws)
        words = {"Base": "base", "Build": "building", "Specific": f"{RACE[k]['name']}-specific work", "Taper": "taper"}
        out.append("The shape: " + ", ".join(f"{count(n)} week{'s' if count(n) > 1 else ''} of {words[n]}" for n in names) + f". The biggest week is {top['km']:.0f} km and the longest run {max(w['long_min'] for w in normal):.0f} min.")
        out.append(f"{KEY[k][0].upper() + KEY[k][1:]}, so that's where the key sessions go." if g.get("aim") != "finish" else "You want to finish well, so most of it is easy running, and the long run does the real work.")
        if len(ws) > RACE[k]["usual"][1] + 4:
            out.append(f"You have more time than a {RACE[k]['name']} plan needs, so the first weeks simply build a base.")
    elif g["kind"] == "maintain":
        out.append(f"Every normal week stays close to {g.get('anchor_km') or km:g} km, on as few runs as that allows. One session a week has some speed in it, because that's what keeps fitness when volume doesn't grow.")
    elif g["kind"] == "general":
        out.append({"endurance": "The long run and the total grow in small steps, with some steady work to make easy feel easier.", "speed": "The distance stays almost the same, and the faster session does the work.",
                    "habit": "The runs are short and regular. Showing up matters more than any single run.", "variety": "The harder session changes every week, so it stays interesting and trains a bit of everything."}[g.get("focus") or "endurance"]
                   + " I plan four weeks at a time, with a lighter week in each block.")
    elif g["kind"] == "recover":
        out.append(f"A {race_name(g['km'])} leaves small damage that you can't always feel. So first some days fully off, then easy running only. After that we pick what's next.")
    hard = max((sum(is_hard(s) and s["kind"] != "race" for s in w["sessions"]) for w in ws), default=0)
    if g["kind"] in ("race", "general"):
        why = "because you're still fairly new to this" if p["level"] == "new" else "because of your injury history" if p.get("injury_prone") else "with easy days around them" if hard > 1 else "and everything else is easy"
        out.append(f"{['No hard sessions at all', 'At most one hard day a week', 'Up to two hard days a week'][min(hard, 2)]}, {why if hard else 'just easy running'}.")
    if p.get("avoid") and "intervals" in p["avoid"]:
        out.append("You don't like intervals, so I use hills, steady runs and playful changes of pace instead.")
    if p.get("max_min"):
        out.append(f"Runs on normal days stay within your {p['max_min']} minutes. Only the long run can be longer.")
    return out


# ---------------------------------------------------------------- small asks
FEELS = {"easy": 3, "recovery": 2, "long": 5, "runwalk": 5, "strides": 4, "sub_t": 7, "tempo": 7, "mp": 6, "hm": 7, "tenk": 8, "intervals": 8, "hills": 8, "fartlek": 7}  # RPE a session should end on


def pattern(runs):
    """Too hard or too easy, from the last runs together: [(kind, rpe, over the HR cap?)] newest first. One run is never a pattern."""
    rated = [(rpe - FEELS.get(kind, 4), over) for kind, rpe, over in runs if rpe][:6]
    if len(rated) < 4:
        return None
    if sum(gap >= 2 or over for gap, over in rated) >= 3:
        return "hard"
    if sum(gap <= -1 and not over for gap, over in rated) >= 4 and not any(gap >= 2 for gap, _ in rated):
        return "easy"


def single(p, lim, day, minutes, state, hard_near, longest_min=None):
    """One workout for right now. Fresh legs and clear days around it can get something quicker; everything else is easy."""
    p = ready(p) if p.get("goal") else {**ready(p), "goal": {"kind": "general", "focus": "variety"}}
    minutes = int(min(max(minutes, 10), max(60, (longest_min or 60) * 1.1), lim["long_max_min"]))
    if p["level"] == "starting":
        run, walk = 2, 2
        return plan.make(p, lim, day, "runwalk", 0, max(2, (minutes - 10) // (run + walk)), run, walk)
    if state == "tired":
        return plan.make(p, lim, day, "recovery", minutes)
    if state == "fresh" and not hard_near and minutes >= 30 and most_hard(p):
        return plan.make(p, lim, day, "fartlek", 0, max(4, min(12, int((minutes - 15) // 2.5))), 1, 1.5, ends=(10, 5))
    return plan.make(p, lim, day, "strides" if state == "fresh" and minutes >= 25 else "easy", minutes)


def next_goals(p, base_km):
    """What usually comes after this goal, best first."""
    g = p.get("goal") or {"kind": "race", "km": (p.get("race") or {}).get("km") or 42.2}
    k = race_class(g.get("km") or 5)
    up = {5: 10, 10: 21.1, 21: 42.2}.get(k)
    out = []
    if g["kind"] == "start":
        out = [{"label": "Run a faster or easier 5K", "goal": {"kind": "race", "km": 5}}, {"label": "Go for 10K", "goal": {"kind": "race", "km": 10}}, {"label": "Just keep running", "goal": {"kind": "general", "focus": "habit"}}]
    else:
        out = [{"label": "Keep my fitness for a while", "goal": {"kind": "maintain"}}, {"label": "Get fitter, no race", "goal": {"kind": "general", "focus": "endurance"}}]
        if up and base_km >= RACE[race_class(up)]["need"] * .7:
            out.append({"label": f"Try a {race_name(up)}", "goal": {"kind": "race", "km": up}})
        out.append({"label": f"Another {race_name(g.get('km') or 10)}", "goal": {"kind": "race", "km": g.get("km") or 10}})
    return out
