"""Sessions, weeks and seasons. Everything a brain proposes passes through here and through rules.py."""
import re
from datetime import date

from . import calc, rules, workout
from .calc import add_days, bpm, monday, pace
from .store import new_id
from .workout import HARD_KINDS, KINDS, RUN_KINDS

WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
day_name = lambda d: date.fromisoformat(d).strftime("%A")

PROFILE = {"name": "", "lthr": 170, "max_hr": 188, "threshold_pace_secs": None, "easy_pace_secs": None, "thresholds_from": "estimated",
           "days": ["Tue", "Thu", "Sat", "Sun"], "long_day": "Sun", "strength_days": [], "race": None, "goals": {}, "injuries": "",
           "history": "", "climate": "", "devices": "", "onboarded": False,
           # Set by the start questions. Without a goal here the profile is an older marathon plan and keeps its own path.
           "goal": None, "level": "regular", "max_min": None, "avoid": [], "terrain": "", "units": "km", "dials": {"volume": 0, "difficulty": 0}, "away": []}

# One line on purpose, one on feel, for every session a goal plan makes
WHY = {"easy": ("Builds your engine without wearing you down.", "You could talk in full sentences."),
       "recovery": ("Keeps you moving while you recover.", "It should feel almost too slow."),
       "long": ("Teaches your body to keep going for longer.", "Relaxed all the way. You could still chat at the end."),
       "runwalk": ("Gets your legs and lungs used to running, a little at a time.", "Run slowly enough to talk. If you can't, slow down or walk sooner."),
       "strides": ("Easy running with a few short, quick bits to keep your legs lively.", "The quick bits are fast but relaxed, never a sprint."),
       "hills": ("Builds strength and speed with less pounding than flat sprints.", "Strong up, easy jog down. The last one should look like the first."),
       "fartlek": ("Plays with speed by feel, so you get quicker without watching a clock.", "Quicker, not flat out. You should want one more."),
       "tempo": ("Raises the pace you can hold for a long time.", "Comfortably hard: a few words at a time."),
       "sub_t": ("Raises the pace you can hold for a long time.", "Comfortably hard. Finish with one rep in the tank."),
       "intervals": ("Lifts your top end, so every other pace feels easier.", "Hard but even: one or two words at a time. Finish with one rep in the tank."),
       "tenk": ("Gets you used to 10K effort in pieces.", "Hard but even. Finish with one rep in the tank."),
       "hm": ("Gets you used to half-marathon effort.", "Strong and steady. A short sentence is possible."),
       "mp": ("Gets you used to marathon effort.", "Steady. It should feel almost easy at the start."),
       "race": ("This is what you trained for.", "Start slower than you want to. Finish strong."),
       "strength": ("Keeps you strong, which protects your joints.", "Controlled, no failure.")}


def hr_known(profile):
    """Heart-rate targets need a threshold that was measured or set, not guessed. A plan from before goals existed keeps its own."""
    return bool(profile.get("onboarded") and not profile.get("goal")) or not str(profile.get("thresholds_from") or "").startswith("estimated")


def target_type(profile, kind=None):
    """What the runner's workouts are steered by: heart rate once the threshold is known, else a real threshold pace, else effort."""
    if not profile.get("goal"):
        return "hr"
    if kind == "runwalk" or profile["goal"]["kind"] == "start" or profile.get("terrain") == "trail" and not hr_known(profile):
        return "effort"
    return "hr" if hr_known(profile) else "pace" if profile.get("threshold_pace_secs") else "effort"


def pace_at(pct, profile):
    """Seconds per km at a % of LTHR, from the runner's own easy and threshold paces."""
    easy = profile.get("easy_pace_secs") or 405
    thr = profile.get("threshold_pace_secs") or easy * 0.78
    share = (min(max(pct, 70), 105) - 80) / 17
    return easy + (thr - easy) * share


def step_pace(s, profile):
    if s.get("z") == "walk":
        return 660  # 5.5 km/h
    return pace_at((s["lo"] + s["hi"]) / 2 if s["lo"] else 103, profile)  # strides, hills and pick-ups


def km_of(steps, profile):
    return round(sum(s["secs"] / step_pace(s, profile) for s in workout.flat(steps)), 1)


AT = {"mp": "marathon effort", "hm": "half-marathon effort", "tempo": "steady effort"}


def title_of(kind, minutes, reps, work_min, at=None):
    if kind == "runwalk":
        return f"Run-walk {round(minutes)} min" if reps > 1 else f"Steady run {work_min:g} min"
    if kind == "strides":
        return f"Easy {round(minutes)} min with strides"
    if kind == "long" and at:
        return f"Long run {round(minutes)} min with {f'{reps}×' if reps > 1 else ''}{work_min:g} min at {AT[at]}"
    if kind in workout.FREE_REPS and reps:
        return f"{KINDS[kind]} {reps}×{f'{round(work_min * 60)} s' if work_min < 1 else f'{work_min:g} min'}"
    if reps == 1 and work_min and kind in workout.WORK_ZONE:
        return f"{KINDS[kind]} {work_min:g} min"
    if reps and work_min and kind in workout.WORK_ZONE:
        return f"{KINDS[kind]} {reps}×{work_min:g} min"
    return f"{KINDS[kind]} {round(minutes)} min" if kind in ("easy", "recovery", "long") else KINDS[kind]


def make(profile, limits, day, kind, minutes=0, reps=0, work_min=0, rest_min=0, note="", at=None, ends=None, **extra):
    """One planned session. Titles, distance, caps and steps are computed; only the shape comes from outside."""
    if profile.get("goal"):
        return _make_goal(profile, limits, day, kind, minutes, reps, work_min, rest_min, note, at, ends, extra)
    steps = workout.build(kind, minutes, reps, work_min, rest_min)
    minutes = workout.total_min(steps) if steps else minutes
    cap, known = rules.hr_cap(kind, profile, limits), hr_known(profile)
    lthr = profile["lthr"]
    note = " ".join(x for x in re.split(r"(?<=[.!?])\s+", note.strip()[:200]) if not re.search(r"\bHR\b|\bbpm\b", x))  # heart-rate targets come from code only
    target = None
    if kind in workout.WORK_ZONE:
        lo, hi = workout.WORK_ZONE[kind]
        target = "Reps by pace, not HR: it lags." if kind == "intervals" else f"Reps at HR {bpm(lo, lthr)}–{bpm(hi, lthr)}." if known else "Reps by effort."
        target += " Finish with one rep in the tank."
    elif cap and kind in ("easy", "long", "recovery"):
        target = f"HR {cap} or lower."
    return {"id": new_id(), "date": day, "kind": kind, "title": title_of(kind, minutes, reps, work_min), "minutes": minutes,
            "km": km_of(steps, profile) if steps else extra.pop("km", 0), "hard_min": workout.hard_min(steps), "steps": steps, "hr_cap": cap,
            "shape": {"reps": reps, "work_min": work_min, "rest_min": rest_min}, "note": note,
            "intent": " ".join(x for x in (note, target) if x), "status": "planned", "origin": "runharness", "sync": "local", **({} if known else {"target": "effort"}), **extra}


def _make_goal(profile, limits, day, kind, minutes, reps, work_min, rest_min, note, at, ends, extra):
    """The same session for a goal plan: it says why it is there, how it should feel, and uses the one target this runner can follow."""
    ends = tuple(ends or (15, 10))
    if kind in workout.REP_KINDS and not (reps and work_min):
        kind = "easy"
    steps = workout.build(kind, minutes, reps, work_min, rest_min, at, ends)
    minutes = workout.total_min(steps) if steps else minutes
    target, zone = target_type(profile, kind), at or kind
    cap = rules.hr_cap(zone, profile, limits)
    why, feel = WHY.get(kind, ("", ""))
    if at:
        why, feel = f"Long running with a taste of {AT[at]}.", "Easy first. The faster part is steady, never a race."
    note = note.strip()[:200] or why
    how = None
    if target == "hr" and kind in workout.WORK_ZONE | {"long": 0} and zone in workout.WORK_ZONE and zone != "intervals":
        lo, hi = workout.WORK_ZONE[zone]
        how = f"Faster parts at HR {bpm(lo, profile['lthr'])}–{bpm(hi, profile['lthr'])}."
    elif target == "hr" and cap and kind in ("easy", "long", "recovery", "strides"):
        how = f"HR {cap} or lower."
    elif target == "pace" and zone in workout.ZONES and workout.ZONES[zone][1]:
        lo, hi = workout.ZONES[zone][1]
        how = f"{'Easy' if kind in ('easy', 'long', 'recovery') and not at else 'Faster'} parts at {pace(profile['threshold_pace_secs'] * 100 / hi, 1)}–{pace(profile['threshold_pace_secs'] * 100 / lo, 1)} per km."
    shape = {"reps": reps, "work_min": work_min, "rest_min": rest_min, "ends": list(ends), **({"at": at} if at else {})}
    km = extra.pop("km", 0)
    if kind == "long" and minutes >= 90:
        extra["cues"] = ["Take about 30 g of carbs every 30 to 40 minutes, like a gel or half a banana and some sports drink. Sip water."] + (["Practise your race-day breakfast and what you'll eat on the day."] if (profile["goal"].get("km") or 0) > 20 and minutes >= 120 else [])
    return {"id": new_id(), "date": day, "kind": kind, "title": title_of(kind, minutes, reps, work_min, at), "minutes": minutes, "km": km_of(steps, profile) if steps else km,
            "hard_min": workout.hard_min(steps), "steps": steps, "hr_cap": cap, "shape": shape, "note": note, "feel": feel, "target": target,
            "intent": " ".join(x for x in (note, feel, how) if x), "status": "planned", "origin": "runharness", "sync": "local", **extra}


def reshape(s, profile, limits, **change):
    """The same session, changed: keeps its id, so the calendar entry is updated and not duplicated."""
    kind = change.get("kind", s["kind"])
    shape = s.get("shape") or {}
    same = kind == s["kind"]
    more = {k: shape.get(k) for k in ("at", "ends") if same and shape.get(k)}
    n = make(profile, limits, change.get("date", s["date"]), kind, change.get("minutes", s["minutes"]),
             *(change.get(k, shape.get(k, 0) if same else 0) for k in ("reps", "work_min", "rest_min")), note=change.get("note", s.get("note", "") if same else ""), **more)
    if "minutes" in change and same and shape.get("reps") and "reps" not in change and kind != "strides":  # a shorter hard session loses reps, not warm-up
        block = (shape["work_min"] + shape["rest_min"]) or 1
        reps = max(1, min(shape["reps"], int((change["minutes"] - (sum(more["ends"]) if more.get("ends") and kind != "runwalk" else 10 if kind == "runwalk" else 25)) // block)))
        n = make(profile, limits, n["date"], kind, change["minutes"] if kind == "long" else 0, reps, shape["work_min"], shape["rest_min"], note=n["note"], **more)
    if same and "minutes" not in change and not change.get("reps") and s.get("origin") == "calendar":
        n = {**s, "date": n["date"]}
    return {**n, "id": s["id"], "event_id": s.get("event_id"), "origin": s.get("origin", "runharness"), "sync": s.get("sync", "local"), "status": s.get("status", "planned")}


def from_event(e, profile, limits):
    """A calendar event made elsewhere, read into our shape. RunHarness never edits or deletes it."""
    steps = [s for s in workout.from_doc(e.get("workout_doc")) if s.get("reps") or s.get("lo")]
    name = e.get("name") or "Workout"
    low, sport = name.lower(), e.get("type")
    hard = workout.hard_min(steps) if steps else 0
    minutes = workout.total_min(steps) if steps else round((e.get("moving_time") or 0) / 60)
    kind = ("race" if str(e.get("category", "")).startswith("RACE") else "strength" if sport == "WeightTraining" else
            "long" if "long" in low else "test_lt1" if "lt1" in low else "sub_t" if hard or "sub-t" in low or "threshold" in low else
            "mp" if any(w in low for w in ("marathon pace", " mp")) else "intervals" if "interval" in low else "easy")
    s = make(profile, limits, e["start_date_local"][:10], kind, minutes, km=round((e.get("distance") or 0) / 1000, 1))
    leaf = workout.flat(steps)
    return {**s, "id": f"cal{e['id']}", "title": name[:80], "minutes": minutes, "steps": steps if leaf else s["steps"], "hard_min": hard,
            "km": km_of(steps, profile) if leaf else round((e.get("distance") or 0) / 1000, 1) or s["km"], "event_id": e["id"], "origin": "calendar", "sync": "written"}


def draft_week(week, target_km, phase, profile, limits, last_quality=None, easier=False, down=False, long_km=None):
    """A sound week built only from rules. It is the brain's starting point and the fallback when its own week breaks a rule."""
    days = [add_days(week, WD.index(d)) for d in profile["days"]]
    long_day = add_days(week, WD.index(profile["long_day"]))
    others = sorted(d for d in days if d != long_day)
    easy = profile.get("easy_pace_secs") or 405
    out, km_left = [], target_km
    if long_day in days or not others:
        long_km = min(long_km, target_km * 0.5) if long_km else round(target_km * (0.38 if len(days) <= 4 else 0.32), 1)
        out.append(make(profile, limits, long_day, "long", max(40, 5 * round(long_km * easy / 60 / 5))))
        km_left -= out[-1]["km"]
    want = 0 if easier else 1 if down else {"Base": 1, "Build": 2, "Specific": 2, "Taper": 1}[phase]
    quality = []
    for d in others[len(others) // 2:] + others[:len(others) // 2]:
        near = {add_days(d, 1), add_days(d, -1)}
        if len(quality) < want and len(others) - len(quality) > 1 and not near & set(quality) and add_days(d, 1) != long_day:
            quality.append(d)
    q = last_quality or {"reps": 3, "work_min": 8, "rest_min": 2}
    if down:  # a down week keeps the rhythm: same quality, one rep less
        q = {**q, "reps": max(2, q["reps"] - 1)}
    for i, d in enumerate(quality):
        s = make(profile, limits, d, "sub_t", 0, q["reps"], q["work_min"], q["rest_min"]) if i == 0 else make(profile, limits, d, "mp", 0, 2, 15, 3)
        out.append(s)
        km_left -= s["km"]
    rest = [d for d in others if d not in quality]
    for d in rest:
        out.append(make(profile, limits, d, "easy", min(90, max(25, 5 * int(km_left / len(rest) * easy / 60 / 5)))))
    for name in profile.get("strength_days") or []:
        d = add_days(week, WD.index(name))
        if add_days(d, 1) != long_day:
            out.append(make(profile, limits, d, "strength", 40, note="Controlled, no failure."))
    return sorted(out, key=lambda s: s["date"])


def next_target(week, history, limits, season=None):
    """Weekly km to aim for: the season outline when there is one, always inside the normal increase."""
    base_key, _ = rules.base_week({k: v["km"] for k, v in history.items()}, week, limits)
    base = (history.get(base_key) or {}).get("km") or 0
    due = bool(rules.down_week_flag(week, base, history, limits))
    row = next((r for r in season or [] if r["week"] == week), None)
    if due or (row and row["down"]):
        return round(base * (1 - (limits["down_week_min"] + limits["down_week_max"]) / 200), 1), True
    ceiling = base * (1 + limits["week_up_normal"] / 100)
    return round(min(row["km"], ceiling) if row and base else base * 1.05, 1), False


def longest_run(race_km):
    """How long the long run should get before the taper."""
    return 30 if race_km >= 40 else 19 if race_km >= 20 else 15 if race_km >= 9 else 12


def season(start, race_date, current_km, limits, peak=None, race_km=42.2, since_down=0, long_km=None):
    """Week-by-week outline to race day: distance, phase, down weeks and long runs. The long run grows by at most 2 km a week."""
    out, km = [], max(current_km, 10)
    long = long_km or km * 0.38
    weeks = (date.fromisoformat(monday(race_date)) - date.fromisoformat(monday(start))).days // 7
    peak = peak or min(max(current_km * 1.7, 30), 90)
    best = km
    for i in range(weeks + 1):
        wk = add_days(monday(start), 7 * i)
        left, phase = weeks - i, rules.phase_of(wk, race_date)
        down = False
        if left == 0:
            this = best * 0.35
        elif left <= 2:
            this = best * (0.75 if left == 2 else 0.55)
        elif since_down >= limits["down_every_max"] - 1:
            this, down = km * (1 - (limits["down_week_min"] + limits["down_week_max"]) / 200), True
        else:
            km = min(km * 1.06 if i else km, peak)
            this = best = max(km, 0)
        since_down = 0 if down else since_down + 1
        if not down and left > 2 and i:
            long = min(long + 2, this * 0.5, longest_run(race_km))
        out.append({"week": wk, "phase": phase, "km": round(this), "long_km": round(long * (0.7 if down or left == 2 else 0.5 if left == 1 else 1)) if left else 0, "down": down,
                    "race": left == 0})
    return out


def test_sessions():
    return {"test_lt1": "Flat route, steady pace: whatever gives you about 85% LTHR in the first 5 minutes, then hold that pace. The drift is the result.",
            "test_tt": "After the warm-up, run 30 minutes as hard as you can hold evenly. The last 20 minutes give your threshold heart rate."}
