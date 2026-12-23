"""Structured workouts in Intervals.icu text form: build, parse, total, and verify after a write.

Intervals.icu silently drops absolute bpm targets, and drops repeats without blank lines around them.
So targets are % LTHR or % of threshold pace, blocks are always separated, and every write is read back and compared.
A workout uses one target type. "Free" steps (walk, strides, hills, or a whole workout by effort) carry a word and no target.
"""
import re

EASY, FLOAT = (76, 85), (65, 84)
HARD_FROM = 91  # % LTHR; steps at or above this count as hard minutes
SHORT_REP_SECS = 180  # reps shorter than this are judged by pace, because HR lags

# zone: (% LTHR, % of threshold pace, the word for it). Steps keep % LTHR as their intensity whatever the watch target is.
ZONES = {"easy": ((76, 85), (74, 84), "Easy"), "jog": ((65, 84), (60, 78), "Easy jog"), "recovery": ((65, 80), (66, 78), "Very easy"),
         "mp": ((86, 90), (86, 92), "Steady"), "tempo": ((91, 95), (92, 96), "Comfortably hard"), "hm": ((92, 96), (93, 98), "Comfortably hard"),
         "sub_t": ((96, 98), (96, 100), "Comfortably hard"), "tenk": ((97, 101), (100, 104), "Hard but even"), "intervals": ((99, 105), (104, 109), "Hard but even"),
         "walk": (None, None, "Walk"), "stride": (None, None, "Fast and relaxed"), "hill": (None, None, "Uphill strong"), "pickup": (None, None, "Quicker by feel")}
HARD_FREE = {"hill", "pickup"}  # free steps that count as hard minutes

STEP = re.compile(r"^-\s*(?:([A-Za-z][A-Za-z ]*?)\s+)?((?:\d+(?:\.\d+)?[hms])+)(?:\s+(\d+)(?:-(\d+))?%\s*(LTHR|Pace))?\s*$", re.I)
REPS = re.compile(r"^(\d+)x$", re.I)


def step(minutes, zone):
    return {"secs": round(minutes * 60), "lo": zone[0], "hi": zone[1]}


def zstep(minutes, zone):
    lo, hi = ZONES[zone][0] or (None, None)
    return {"secs": round(minutes * 60), "lo": lo, "hi": hi, "z": zone}


def dur_text(secs):
    if secs % 60 == 0:
        return f"{secs // 60}m"
    return f"{secs // 60}m{secs % 60}s" if secs > 60 else f"{secs}s"


def to_text(steps, target="hr"):
    """Steps -> Intervals.icu text, with the blank lines around repeats that its parser needs."""
    def line(s):
        if target == "effort" or not s["lo"]:
            return f"- {ZONES[s.get('z') or 'easy'][2]} {dur_text(s['secs'])}"
        if target == "pace":
            lo, hi = ZONES[s.get("z") or "easy"][1]
            return f"- {dur_text(s['secs'])} {lo}-{hi}% Pace"
        return f"- {dur_text(s['secs'])} {s['lo']}-{s['hi']}% LTHR"
    blocks = [f"{s['reps']}x\n" + "\n".join(map(line, s["steps"])) if "reps" in s else line(s) for s in steps]
    return "\n\n".join(blocks) if any("reps" in s for s in steps) else "\n".join(blocks)


def _secs(text):
    return round(sum(float(n) * {"h": 3600, "m": 60, "s": 1}[u.lower()] for n, u in re.findall(r"([\d.]+)([hms])", text, re.I)))


def parse(text):
    """The workout as we mean it. Raises ValueError on any step line that Intervals.icu would not keep."""
    steps, block = [], None
    for raw in text.splitlines():
        line = raw.strip()
        if m := REPS.match(line):
            block = {"reps": int(m[1]), "steps": []}
            steps.append(block)
        elif line.startswith("-"):
            m = STEP.match(line)
            if not m or not (m[1] or m[3]):
                raise ValueError(f"Step needs a duration and a % LTHR target: {line!r}")
            s = {"secs": _secs(m[2]), "lo": int(m[3]) if m[3] else None, "hi": int(m[4] or m[3]) if m[3] else None}
            if (m[5] or "").lower() == "pace":
                s["unit"] = "pace"
            (block["steps"] if block else steps).append(s)
        elif not line and block and block["steps"]:
            block = None
    return steps


def flat(steps):
    return [leaf for s in steps for leaf in (flat(s["steps"]) * s["reps"] if "reps" in s else [s])]


def total_min(steps):
    return round(sum(s["secs"] for s in flat(steps)) / 60, 1)


def hard_min(steps):
    return round(sum(s["secs"] for s in flat(steps) if (s["lo"] or 0) >= HARD_FROM or s.get("z") in HARD_FREE) / 60, 1)


def work_min(steps):
    """Minutes that are not easy, marathon effort included: what the easy-share bands are measured against."""
    return round(sum(s["secs"] for s in flat(steps) if (s["lo"] or 0) >= 86 or s.get("z") in HARD_FREE) / 60, 1)


def from_doc(doc, pace=False):
    """Intervals.icu workout_doc steps -> our steps. Missing targets become None so verify() can see them."""
    out = []
    for s in (doc or {}).get("steps") or []:
        if s.get("reps") and s.get("steps"):
            out.append({"reps": s["reps"], "steps": from_doc(s, pace)})
            continue
        if pace and "%" in str((s.get("pace") or {}).get("units")):
            x = s["pace"]
            out.append({"secs": round(s.get("duration") or 0), "lo": x.get("start", x.get("value")), "hi": x.get("end", x.get("value")), "unit": "pace"})
            continue
        hr = s.get("hr") or {}
        pct = "lthr" in (hr.get("units") or "").lower()
        lo, hi = hr.get("start", hr.get("value")), hr.get("end", hr.get("value"))
        out.append({"secs": round(s.get("duration") or 0), "lo": lo if pct else None, "hi": hi if pct else None})
    return out


def verify(text, doc):
    """Compare what we wrote with what Intervals.icu kept. Returns a list of problems; empty means it survived."""
    want, got, bad = parse(text), from_doc(doc, pace=True), []
    reps = lambda steps: [s["reps"] for s in steps if "reps" in s]
    if reps(want) != reps(got):
        bad.append(f"Repeats changed: wrote {reps(want) or 'none'}, calendar kept {reps(got) or 'none'}.")
    if total_min(want) != total_min(got):
        bad.append(f"Total time changed: wrote {total_min(want):g} min, calendar kept {total_min(got):g} min.")
    kind = "pace" if any(s.get("unit") for s in flat(want)) else "heart-rate"
    missing = max(0, sum(s["lo"] is None for s in flat(got)) - sum(s["lo"] is None for s in flat(want)))
    key = lambda s: (s["secs"], s["lo"], s["hi"], s.get("unit"))
    if missing:
        bad.append(f"{missing} step(s) lost their {kind} target.")
    elif not bad and [key(s) for s in flat(want)] != [key(s) for s in flat(got)]:
        bad.append("Some steps came back with a different duration or target.")
    return bad


# What a brain may ask for. Code turns these few numbers into steps, so the format is always valid.
KINDS = {
    "easy": "Easy", "recovery": "Recovery jog", "long": "Long run", "sub_t": "Sub-threshold", "tempo": "Tempo",
    "mp": "Marathon-pace blocks", "intervals": "Intervals", "test_lt1": "LT1 drift test", "test_tt": "30-min time trial",
    "strength": "Strength", "rest": "Rest", "race": "Race",
    "runwalk": "Run-walk", "strides": "Easy with strides", "hills": "Hill repeats", "fartlek": "Fartlek", "hm": "Half-marathon effort", "tenk": "10K effort",
}
HARD_KINDS = {"sub_t", "tempo", "mp", "intervals", "test_lt1", "test_tt", "race", "hills", "fartlek", "hm", "tenk"}
RUN_KINDS = set(KINDS) - {"strength", "rest"}
WORK_ZONE = {"sub_t": (96, 98), "tempo": (91, 95), "mp": (86, 90), "intervals": (99, 105), "hm": (92, 96), "tenk": (97, 101)}
FREE_REPS = {"hills": "hill", "fartlek": "pickup"}  # quality by feel: no target on the fast part
REP_KINDS = set(WORK_ZONE) | set(FREE_REPS)


def is_hard(s):
    """A hard day: a hard kind, or a long run with race-effort blocks in it."""
    return s["kind"] in HARD_KINDS or bool((s.get("shape") or {}).get("at"))


def build(kind, minutes=0, reps=0, work_min=0, rest_min=0, at=None, ends=None):
    if kind in ("rest", "strength", "race"):
        return []
    if kind == "recovery":
        return [{**step(minutes, (65, 80)), "z": "recovery"}] if ends else [step(minutes, (65, 80))]
    if kind == "test_lt1":
        return [step(10, EASY), step(60, (84, 86)), step(10, EASY)]
    if kind == "test_tt":
        return [step(15, EASY), step(30, (95, 105)), step(10, EASY)]
    if kind == "runwalk":  # five minutes of walking either side, like the NHS plan
        if reps <= 1:
            return [zstep(5, "walk"), zstep(work_min or max(minutes - 10, 5), "easy"), zstep(5, "walk")]
        return [zstep(5, "walk"), {"reps": reps, "steps": [zstep(work_min, "easy"), zstep(rest_min, "walk")]}, zstep(5, "walk")]
    if kind == "strides":
        reps = reps or 4
        return [zstep(max(minutes - 2 * reps, 10), "easy"), {"reps": reps, "steps": [zstep(1 / 3, "stride"), zstep(5 / 3, "jog")]}]
    if kind == "long" and at and reps and work_min:  # race-effort blocks late in the run, then a short jog home
        inside = reps * (work_min + rest_min)
        return [zstep(max(minutes - inside - 10, 15), "easy"), {"reps": reps, "steps": [zstep(work_min, at), zstep(rest_min, "jog")]}, zstep(10, "easy")]
    if kind in FREE_REPS and reps and work_min:
        warm, cool = ends or (15, 10)
        return [zstep(warm, "easy"), {"reps": reps, "steps": [zstep(work_min, FREE_REPS[kind]), zstep(rest_min or work_min, "jog")]}, zstep(cool, "easy")]
    if kind in WORK_ZONE and reps and work_min:
        tag = lambda s, z: {**s, "z": z} if ends else s  # plans made before zones had names stay exactly as they were
        block = [tag(step(work_min, WORK_ZONE[kind]), kind)] + ([tag(step(rest_min, FLOAT), "jog")] if rest_min else [])
        warm, cool = ends or (15, 10)
        spare = minutes - reps * (work_min + rest_min) - warm - cool
        if spare > 0:  # e.g. marathon-pace blocks inside a longer run: the rest is easy running up front
            warm += spare
        body = [{"reps": reps, "steps": block}] if reps > 1 or not ends else [block[0]]
        return [tag(step(warm, EASY), "easy"), *body, tag(step(cool, EASY), "easy")]
    return [step(minutes, EASY)]
