"""Plans for every goal, 3 to 6 days, low to high volume, short to long timelines. Each one passes every limit or is declined with a reason.

Run it alone for the numbers:  uv run python tests/sweep.py
"""
import collections
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import product

from runharness import calc, planner, rules
from runharness.calc import add_days

START, LIM = "2030-05-13", rules.DEFAULTS
DAYS = {2: "Wed Sun", 3: "Tue Thu Sun", 4: "Tue Thu Sat Sun", 5: "Mon Tue Thu Sat Sun", 6: "Mon Tue Wed Thu Sat Sun"}
EASY = {"starting": 480, "new": 450, "regular": 390, "experienced": 330}


def cases():
    volumes = [(0, "starting"), (8, "new"), (15, "new"), (22, "regular"), (30, "regular"), (45, "regular"), (45, "experienced"), (70, "experienced")]
    for (km, level), n in product(volumes, DAYS):
        for dist, weeks, aim in product((5, 10, 21.1, 42.2), (3, 6, 9, 12, 16, 20, 28), ("finish", "faster")):
            yield km, level, n, {"kind": "race", "km": dist, "date": add_days(START, 7 * weeks + 6), "aim": aim}, {}
        for focus in planner.FOCUS:
            yield km, level, n, {"kind": "general", "focus": focus}, {}
        yield km, level, n, {"kind": "maintain", "anchor_km": max(km, 6)}, {}
        for off, cause in product((1, 2, 4, 8, 16), ("life", "injury")):
            yield km, level, n, {"kind": "comeback", "weeks_off": off, "before_km": km, "cause": cause}, {}
        for dist in (5, 10, 21.1, 42.2):
            yield km, level, n, {"kind": "recover", "km": dist, "date": add_days(START, -1)}, {}
        for limit in ({}, {"max_min": 25}, {"max_min": 30}):
            yield km, level, n, {"kind": "start", "km": 5}, limit
    # The life around it: little time, both dials at their ends, injury-prone, dislikes intervals, strength days, flat roads, time away
    for (km, level), n, dist, more in product(volumes[2:7:2], (3, 4, 5), (5, 10, 21.1, 42.2), (
            {"max_min": 45}, {"max_min": 60}, {"dials": {"volume": 2, "difficulty": 2}}, {"dials": {"volume": -2, "difficulty": -2}}, {"dials": {"volume": 2, "difficulty": -1}}, {"injury_prone": True},
            {"avoid": ["intervals", "tenk"]}, {"strength_days": ["Mon", "Fri"]}, {"terrain": "flat"}, {"away": [{"from": add_days(START, 28), "to": add_days(START, 34), "mode": "none"}]},
            {"away": [{"from": add_days(START, 30), "to": add_days(START, 44), "mode": "none"}]}, {"away": [{"from": add_days(START, 21), "to": add_days(START, 27), "mode": "easy"}]}, {"tune": True})):
        g = {"kind": "race", "km": dist, "date": add_days(START, 7 * 14 + 6), "aim": "faster"}
        if more == {"tune": True}:
            if dist < 21:
                continue
            g, more = {**g, "tuneups": [{"date": add_days(START, 7 * 7 + 6), "km": 10, "name": "Town 10K"}]}, {}
        yield km, level, n, g, more
    # In the middle of training for it, going ahead against advice, and with numbers of their own
    for (km, level), n, dist, weeks, more in product(volumes[1:], (3, 4, 5), (10, 21.1, 42.2), (4, 8, 12), ({"mid": 1}, {"mid": 1, "max_min": 60}, {}, {"peak_km": 1.5}, {"peak_km": 1.8, "peak_long": 1.6, "peak_sure": True}, {"peak_km": .7})):
        g = {"kind": "race", "km": dist, "date": add_days(START, 7 * weeks + 6), "aim": "faster", "anyway": True}
        yield km, level, n, {**g, "since": add_days(START, -7 * max(14 - weeks, 0))} if "mid" in more else g, {k: round(v * km * (.36 if k == "peak_long" else 1), 1) if k in ("peak_km", "peak_long") else v for k, v in more.items()}


def one(case):
    km, level, n, goal, more = case
    easy = EASY[level]
    ws = {add_days(START, -7 * i): {"km": km, "minutes": km * easy / 60, "runs": min(n, 5), "longest_km": round(km * .36, 1), "split": [1, 0, 0]} for i in range(1, 9)} if km else {}
    if goal["kind"] == "comeback":
        ws = {k: v for k, v in ws.items() if k < add_days(START, -7 * goal["weeks_off"])}
    p = {"goal": goal, "days": DAYS[n].split(), "long_day": "Sun", "level": level, "easy_pace_secs": easy, "onboarded": True, **more}
    mid = p.pop("mid", None)
    base = planner.baseline(ws, START, START, easy, km, mid=bool(mid))
    r = planner.propose(p, base, START, LIM, first_index=(calc.D(START) - calc.D(goal["since"])).days // 7 if mid else 0, new=True)
    label = f"{km} km, {level}, {n} days, {goal['kind']} {goal.get('km', goal.get('focus', ''))} {goal.get('date', goal.get('weeks_off', ''))} {goal.get('aim', '')} {more or ''}"
    if not r["ok"]:
        bug = goal.get("anyway") or "I couldn't make this one safe" in r["why"] or not (r.get("dial") or r.get("better"))
        return ("failed" if bug else "declined"), goal["kind"], label, r["why"]
    bad = planner.check(r["profile"], r, base, LIM)  # judged again from scratch
    normal = [w["km"] for w in r["weeks"] if not w["down"]]
    if goal["kind"] == "comeback" and n > 2 and r["profile"]["goal"]["kind"] == "comeback" and normal[-1] < min(.6 * km, 1.4 * normal[0]):
        bad = [f"The way back goes nowhere: {normal}"]
    return ("failed" if bad else "made"), goal["kind"], label, bad and str(bad[0])


def run(workers=2):
    todo = list(cases())
    with ProcessPoolExecutor(workers) as pool:  # two at a time keeps a laptop cool
        return list(pool.map(one, todo, chunksize=40))


if __name__ == "__main__":
    out = run()
    by = collections.Counter((k, s) for s, k, *_ in out)
    for kind in planner.GOALS:
        print(f"{kind:9} made {by[kind, 'made']:5}  declined {by[kind, 'declined']:5}  failed {by[kind, 'failed']:3}")
    print("total    ", dict(collections.Counter(s for s, *_ in out)), "of", len(out))
    for s, _, label, why in [x for x in out if x[0] == "failed"][:int(sys.argv[1]) if len(sys.argv) > 1 else 12]:
        print("FAILED", label, "\n      ", why)
