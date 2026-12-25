"""What each screen shows, computed here so the page only draws."""
import re

from . import calc, life, plan, planner, rules, workout
from .calc import D, add_days, bpm, hm, monday, pace
from .plan import day_name
from .workout import RUN_KINDS, is_hard

when = lambda c, d: "Today" if d == c.today else "Tomorrow" if d == add_days(c.today, 1) else day_name(d)
FELT = ("too_hard", "old_injury", "pain_watch", "kick", "overtraining")  # flags that come from the runner's own words or effort
STATE = {"go": "Go", "watch": "Watch", "easy": "Easy only", "unknown": "Not enough data"}


def session(s, c=None):
    if not s:
        return None
    p, tgt = c.profile if c else {"lthr": 0}, s.get("target") or "hr"
    out = {k: s.get(k) for k in ("id", "date", "kind", "title", "minutes", "km", "hr_cap", "intent", "note", "feel", "cues", "target", "main", "status", "sync", "sync_error", "origin", "run_id", "shape")}
    out["profile"] = [[x["secs"], x["lo"], x["hi"]] for x in workout.flat(s.get("steps") or [])]
    steps, walk = s.get("steps") or [], s["kind"] == "runwalk"
    inner = lambda x: "Walk" if x.get("z") == "walk" else "Run" if walk else "Work" if _work(x) else "Easy jog"
    name = lambda x, i, n: "Walk" if x.get("z") == "walk" else "Run" if walk else "Work" if _work(x) else "Steady" if n == 1 else "Warm-up" if i == 0 else "Cool-down" if i == n - 1 else "Easy jog"
    out["steps"] = [{"reps": x["reps"], "rows": [_step(y, inner(y), p, tgt) for y in x["steps"]]} if "reps" in x else _step(x, name(x, i, len(steps)), p, tgt) for i, x in enumerate(steps)]
    out["hard"], out["day"] = is_hard(s), day_name(s["date"])
    return out


def _work(x):
    return (x.get("lo") or 0) >= 86 or x.get("z") in ("stride", "hill", "pickup")


def _step(x, name, p, target="hr"):
    """One line of a workout, with the one target this runner goes by."""
    paces = (workout.ZONES.get(x.get("z")) or (None, None, ""))[1]
    if x.get("lo") and target == "hr":
        aim = f"HR {bpm(x['lo'], p['lthr'])}–{bpm(x['hi'], p['lthr'])}"
    elif target == "pace" and paces and p.get("threshold_pace_secs"):
        aim = f"{pace(p['threshold_pace_secs'] * 100 / paces[1], 1)}–{pace(p['threshold_pace_secs'] * 100 / paces[0], 1)} per km"
    else:
        aim = (workout.ZONES.get(x.get("z")) or ("", "", ""))[2] if name != "Walk" else ""
    return {"name": name, "time": workout.dur_text(x["secs"]).replace("m", " min"), "hr": aim, "hard": _work(x)}


def proposal(p, c):
    if not p:
        return None
    return {**{k: p.get(k) for k in ("id", "status", "kind", "title", "reason", "summary", "flags", "rows", "created", "risk")}, "weeks": [{k: w.get(k) for k in ("week", "km", "minutes", "down", "race", "phase")} for w in p.get("weeks") or []],
            "changes": [{"date": x["date"], "day": day_name(x["date"]), "before": session(x.get("before"), c), "after": session(x.get("after"), c)} for x in p.get("changes", [])]}


def recovery(c):
    r = c.recovery()
    gone = [m for m in r["missing"] if m.removesuffix(" baseline") == m or m.removesuffix(" baseline") not in r["missing"]]  # no reading implies no baseline
    words = {"go": "Your body is ready for the plan.", "watch": "One signal is below your normal. Keep the plan, and stay honest about effort.", "easy": "More than one signal is down. Keep it easy today.",
             "unknown": f"I'm missing {' and '.join(gone)}. I'll go by how you feel."}[r["state"]]
    return {**r, "label": STATE[r["state"]], "words": words, "sleep": hm(r["sleep_min"]) if r["sleep_min"] else None}


def stopped(c):
    """What stops training right now, in one line for every screen, or None."""
    if h := c.s.get("hold"):
        return {"kind": "hold", "title": "Training is stopped.", "text": f"You told me about {' and '.join(h['what'])}. Nothing here counts until a doctor has cleared you. Workouts already on your calendar or watch stay there, so skip them."}
    if h := c.s.get("pain_hold"):
        return {"kind": "pain", "title": f"The {h['where']} comes first.", "text": c.hold_line() if h["until"] >= c.today else f"The days off are done. Tell me on Today how the {h['where']} feels before you run."}


def off(c, s):
    """A planned session that an active stop rules out."""
    return s["status"] == "planned" and s["date"] >= c.today and any(f["key"] in ("hold", "pain_hold") for f in c.hold_blocks([s]))


def today(c):
    t, p = c.today, c.profile
    todays = [s for s in c.s.sessions(t, t) if s["kind"] != "rest" and s["status"] in ("planned", "done")]
    nxt, done_today = c.next_session(), [s for s in todays if s["status"] == "done"]
    waiting = next((r for r in reversed(c.s.runs(add_days(t, -2), t)) if not c.s.debrief(r["id"]) and not r.get("placeholder")), None)
    hold, pain, pend = c.s.get("hold"), c.s.get("pain_hold"), c.s.proposals("pending")
    last = next((r for r in reversed(c.s.runs(add_days(t, -3), t)) if c.s.debrief(r["id"])), None)
    note, link = None, None
    if hold:
        head, sub, note = "Stop training.", "See a doctor before you run again.", "You told me about " + " and ".join(hold["what"]) + ". I won't plan anything until a doctor has cleared you."
    elif pain:
        over = t > pain["until"]
        head = f"How is the {pain['where']}?" if over else "No running today."
        sub = "Your days off are done. Tell me before you run." if over else f"Rest the {pain['where']} through {day_name(pain['until'])}, then we look again."
        note = None if pend else "Keep it easy on your feet. If it isn't clearly better when the rest is over, see a physio."
    elif not p["onboarded"]:
        head, sub, note = "What do you want from running?", "Say it in your own words. A few short questions, and you get a plan with the reason for it.", None if c.hub() else "If you use Intervals.icu, connect it in Settings first. Then I read your runs instead of asking about them."
    elif not nxt and life.whats_next(c):
        head, sub = "What's next?", life.whats_next(c)["text"]
    elif not nxt:
        head, sub = ("Rest is the plan.", "Your next run comes when your body is ready.") if (p.get("goal") or {}).get("kind") == "recover" and c.s.get("season") else ("Nothing planned yet.", "Do a weekly review and I'll propose a week.")
    elif nxt["date"] == t:
        head, sub = f"{nxt['title']} today.", nxt["intent"]
    else:
        head, sub = f"{when(c, nxt['date'])}: {_low(nxt['title'])}.", nxt["intent"]
        head = head if done_today else "Rest today."
        sub = sub if done_today else f"{when(c, nxt['date'])}: {_low(nxt['title'])}. {nxt['intent']}"
        if not done_today and (g := goal(c)) and g["starts"]:  # nothing is planned before the first week, and that isn't the same as rest
            head = f"Your plan starts on {day_name(g['starts'])}."
            sub = ("Until then, carry on the way you train now. " if g["trained"] else "") + f"Your first run is {'tomorrow' if when(c, nxt['date']) == 'Tomorrow' else 'on ' + when(c, nxt['date'])}: {_low(nxt['title'])}. {nxt['intent']}"
    if not note:
        if pend:
            note, link = f"I'd like your answer on something: {_low(pend[0]['title'])}.", "plan"
        elif waiting:
            s = c.s.session(waiting.get("session_id") or "")
            note = f"Your {_low((s or waiting).get('title') or waiting['name'])} is in. Tell me how it felt, and I'll look at it with you."
        elif last:
            d = c.s.debrief(last["id"])
            note, link = d.get("today_note") or d["headline"], "run/" + last["id"]
        elif nxt:
            note = "I've got your plan. Tell me how your next run goes."
    wk = c.s.sessions(monday(t), add_days(monday(t), 6))
    tot = this_week(c)
    race, rec = p.get("race"), recovery(c)
    felt = last and not (hold or pain) and last["start"][:10] >= add_days(t, -1) and next((f for f in c.s.debrief(last["id"]).get("flags") or [] if f["level"] in ("act", "warn") and f["key"] in FELT), None)
    if felt and rec["state"] in ("go", "unknown"):  # what the runner says outranks a good score
        rec.update(label="Watch", words=f"Your numbers {'look normal' if rec['state'] == 'go' else 'are incomplete'}, but how you feel counts more. {felt['title']}.")
    if hold or pain:  # a good score must never read as a go-ahead while something else says stop
        rec.update(label="On hold", score=None, words="A doctor's check comes first, whatever the numbers say." if hold else f"The {pain['where']} decides now, not the numbers.")
    return {"date": f"{day_name(t)} {D(t).day} {D(t):%B}", "headline": head, "sub": sub, "note": note, "link": link, "mode": "stop" if hold else "pain" if pain else "new" if not p["onboarded"] else "plan",
            "reassess": bool(pain and t > pain["until"]), "session": session(nxt, c) if not hold and not pain else None, "setup": None if p["onboarded"] else {"brain": bool(c.s.get("brain", {}).get("kind")), "runs": bool(c.hub())}, "waiting": waiting and waiting["id"], "waiting_title": waiting and _low((c.s.session(waiting.get("session_id") or "") or {}).get("title") or waiting["name"]),
            "rest": pain and {"where": pain["where"], "until": day_name(pain["until"]), "left": max(0, (D(pain["until"]) - D(t)).days)},
            "goal": goal(c), "next": None if hold or pain else life.whats_next(c), "answer": life.if_then(p.get("block")), "said": p.get("why") or None, "missed": [s["title"] for s in life.missed_now(c)] if p.get("goal") and not (hold or pain) else [], "units": p["units"],
            "recovery": rec, "week": {"km": tot["done"], "plan": tot["km"], "minutes": round(tot["done_min"]), "plan_minutes": round(tot["minutes"]), "days": [
                {"day": plan.WD[i], "date": d, "items": [{"kind": s["kind"], "status": "off" if off(c, s) else s["status"], "hard": is_hard(s), "title": s["title"]} for s in wk if s["date"] == d and s["status"] != "dropped" and s["kind"] != "rest"] or [{"kind": "easy", "status": "done", "hard": False, "title": r["title"]} for r in ran(c, d)][:1], "today": d == t}
                for i in range(7) for d in [add_days(monday(t), i)]]},
            "phase": c.phase(), "race": race and {"name": race["name"], "days": (D(race["date"]) - D(t)).days}, "road": road(c), "pending": len(pend), "easy_only": c.s.get("easy_only") if (c.s.get("easy_only") or {}).get("until", "") > t else None}


def road(c):
    """The plan as a road: each week's height as a share of the biggest week, and where the runner is now. No unit, so nothing to convert."""
    season, m = c.s.get("season", []), monday(c.today)
    size = "minutes" if (c.profile.get("goal") or {}).get("kind") == "start" else "km"
    top = max((w.get(size) or 0 for w in season), default=0)
    if len(season) < 3 or not top or season[-1]["week"] < m:
        return None
    return {"hills": [round((w.get(size) or 0) / top, 2) for w in season], "now": next((i for i, w in enumerate(season) if w["week"] == m), None)}


def goal(c):
    """The part of Today that fits the goal: a countdown, consistency, or minutes. None for a plan without a goal."""
    p, t = c.profile, c.today
    g, season, m = p.get("goal"), c.s.get("season", []), monday(t)
    if not g:
        return None
    out = {"kind": g["kind"], "line": planner.goal_line(g), "phase": c.phase(), "trained": bool(g.get("trained"))}
    i = next((i for i, w in enumerate(season) if w["week"] == m), None)
    out["starts"] = season[0]["week"] if season and season[0]["week"] > m else None
    if g["kind"] in ("start", "comeback", "recover"):
        out.update(show="steps", week=None if i is None else i + 1, of=len(season))
    if g["kind"] == "race":
        r = life.expected(c)
        out.update(show="countdown", days=(D(g["date"]) - D(t)).days, name=(p.get("race") or {}).get("name"), range=r and r["text"], basis=r and r["basis"], sure=r and r["sure"], week=None if i is None else i + 1, of=len(season))
    if g["kind"] in ("general", "maintain"):  # consistency: how many of the planned runs happened
        rows = []
        for k in range(5, -1, -1):
            wk = add_days(m, -7 * k)
            planned = [s for s in c.s.sessions(wk, add_days(wk, 6)) if s["kind"] in RUN_KINDS and s["status"] in ("planned", "done", "missed")]
            ran = (c.weeks().get(wk) or {}).get("runs") or 0
            if planned or ran:
                rows.append({"week": wk, "done": ran, "plan": max(len(planned), ran), "now": k == 0})
        streak = 0
        for w in reversed([w for w in rows if not w["now"]]):
            if w["done"] < 2:
                break
            streak += 1
        out.update(show="consistency", weeks=rows, streak=streak + bool(rows and rows[-1]["now"] and rows[-1]["done"] >= 2))
    return out


def _low(title):
    return title[0].lower() + title[1:] if title and title.split()[0] in ("Easy", "Long", "Recovery", "Strength", "Rest", "Sub-threshold", "Tempo", "Intervals", "Marathon-pace", "Drop", "Move", "Turn", "Shorten", "Run-walk", "Steady", "Hill", "Playful", "Fartlek", "Your", "A", "Half-marathon", "Add", "No") else title


def this_week(c):
    """What was run so far plus what is still planned, so every screen shows the same total."""
    m, t = monday(c.today), c.today
    done = c.weeks().get(m, {"km": 0, "minutes": 0})
    todo = rules.week_totals([s for s in c.s.sessions(t, add_days(m, 6)) if s["status"] == "planned" and not off(c, s)])
    return {"done": done["km"], "done_min": done["minutes"], "km": round(done["km"] + todo["km"], 1), "minutes": done["minutes"] + todo["minutes"]}


def ran(c, day):
    """Runs that belong to no planned session: extra ones, and those from before the plan."""
    shown = {s.get("run_id") for s in c.s.sessions(day, day) if s["status"] != "dropped"}
    return [{"id": r["id"], "title": r["name"], "km": r.get("km"), "time": hm(r["secs"] / 60) if r.get("secs") else None} for r in c.s.runs(day, day) if r["id"] not in shown]


def week(c, m):
    items = [s for s in c.s.sessions(m, add_days(m, 6)) if s["kind"] != "rest"]
    planned = m <= monday(c.today) and bool(items or c.profile["onboarded"]) or any(p["kind"] == "week" and p.get("week") == m for p in c.s.proposals("approved"))
    live = [s for s in items if s["status"] not in ("dropped", "missed")]
    tot = rules.week_totals([s for s in live if not off(c, s)]) if m != monday(c.today) else this_week(c)
    return {"week": m, "planned": planned, "title": "This week" if m == monday(c.today) else "Next week" if m == add_days(monday(c.today), 7) else f"Week of {D(m).day} {D(m):%b}",
            "km": tot["km"], "time": hm(tot["minutes"]), "days": [{"date": d, "day": day_name(d), "num": D(d).day, "today": d == c.today, "items": [{**session(s, c), "off": off(c, s)} for s in items if s["date"] == d and s["status"] != "dropped"], "ran": ran(c, d)} for i in range(7) for d in [add_days(m, i)]],
            "flags": [f for f in rules.structure_flags(live)], "unsynced": [s.get("sync_error") or "Not on your calendar yet." for s in live if s["origin"] == "runharness" and s["sync"] != "written" and c.today <= s["date"] <= add_days(c.today, 28) and (c.hub() or not c.profile.get("goal"))]}


def plan_view(c):
    m, real = monday(c.today), c.weeks()
    note = lambda kind: (c.s.notes(kind) or [None])[0]
    return {"new": not c.profile["onboarded"], "stop": stopped(c), "goal": goal(c), "next": life.whats_next(c), "dials": c.profile["dials"], "away": [a for a in c.profile.get("away") or [] if a["to"] >= c.today and a["mode"] != "normal"], "days": c.profile["days"], "long_day": c.profile["long_day"], "peak": {"km": c.profile.get("peak_km"), "long": c.profile.get("peak_long")}, **{k: c.profile.get(k) for k in ("max_min", "avoid", "terrain", "strength_days", "level")},
            "tuneups": (c.profile.get("goal") or {}).get("tuneups") or [], "weeks": [week(c, m), week(c, add_days(m, 7))], "proposals": [proposal(p, c) for p in c.s.proposals() if p["status"] in ("pending", "blocked") and not c.s.get("hold")][:5],
            "season": [{**w, "done": real.get(w["week"], {}).get("km"), "now": w["week"] == m} for w in c.s.get("season", [])], "race": c.profile.get("race"), "goals": c.profile["goals"], "phase": c.phase(),
            "review": note("review"), "phase_review": note("phase"), "race_plan": note("race_plan"), "calendar": calendar_state(c), "today": c.today}


def calendar_state(c):
    return "off" if not c.hub() else "on" if c.s.get("calendar_ok") else "ask"


def log_weeks(c):
    """The last 16 weeks without gaps: what was run, week by week. An empty week is a zero, not a hole."""
    w, m, plan_km = c.weeks(), monday(c.today), {x["week"]: x["km"] for x in c.s.get("season", [])}
    first = min((k for k in w if k >= add_days(m, -105)), default=None)
    keys = [k for i in range(15, -1, -1) if first and (k := add_days(m, -7 * i)) >= first]
    row = lambda k: w.get(k) or {}
    return [{"week": k, "km": row(k).get("km") or 0, "minutes": row(k).get("minutes") or 0, "long_km": row(k).get("longest_km") or 0, "runs": row(k).get("runs") or 0, "typed": bool(row(k).get("typed")), "plan": plan_km.get(k), "now": k == m} for k in keys]


def log(c):
    out, t = [], c.today
    for r in reversed(c.s.runs()):
        fb, d = c.s.feedback(r["id"]) or {}, c.s.debrief(r["id"]) or {}
        s = c.s.session(r["session_id"]) if r.get("session_id") else None
        out.append({"id": r["id"], "kind": (s or {}).get("kind") or "easy", "week": monday(r["start"][:10]), "this_week": monday(t), "date": r["start"][:10], "day": f"{day_name(r['start'][:10])[:3]} {D(r['start'][:10]).day} {D(r['start'][:10]):%b}", "title": (s or {}).get("title") or r["name"], "km": r.get("km"),
                    "time": hm(r["secs"] / 60) if r.get("secs") else None, "avg_hr": r.get("avg_hr") and round(r["avg_hr"]), "rpe": fb.get("rpe"), "headline": d.get("headline"), "stop": d.get("stop", False),
                    "pain": [rules.place(n) for n in fb.get("niggles") or []]})
    return {"runs": out, "weeks": log_weeks(c), "minutes": (c.profile.get("goal") or {}).get("kind") == "start"}


def run(c, rid):
    r = c.s.run(rid)
    if not r:
        return None
    fb, d = c.s.feedback(rid) or {}, c.s.debrief(rid)
    s = c.s.session(r["session_id"]) if r.get("session_id") else None
    if d and (d.get("decision") or {}).get("proposal"):
        d["proposal"] = proposal(c.s.proposal(d["decision"]["proposal"]), c)
    if d and d.get("next_session"):
        d["next_session"] = session(d["next_session"], c)
    reps = [{"name": f"Rep {i + 1}", "pace": l.get("pace"), "hr": l.get("avg_hr") and round(l["avg_hr"]), "time": hm(l["secs"] / 60)} for i, l in enumerate(rules.reps_of(r))]
    z = calc.split3(r, c.profile["lthr"], c.limits["easy_top"]) if rules.hr_known(c.profile) else []
    return {"id": rid, "kind": (s or {}).get("kind") or "easy", "date": r["start"][:10], "day": f"{day_name(r['start'][:10])} {D(r['start'][:10]).day} {D(r['start'][:10]):%B}", "title": (s or {}).get("title") or r["name"], "km": r.get("km"), "time": hm(r["secs"] / 60) if r.get("secs") else None,
            "pace": pace(r.get("secs"), r.get("km")), "avg_hr": r.get("avg_hr") and round(r["avg_hr"]), "max_hr": r.get("max_hr") and round(r["max_hr"]), "elev": r.get("elev") and round(r["elev"]), "drift": r.get("decoupling"),
            "load": round(calc.session_load(r["secs"] / 60, fb["rpe"])) if fb.get("rpe") and r.get("secs") else None, "reps": reps, "split": [round(100 * x / sum(z)) for x in z] if sum(z) else None,
            "planned": session(s, c), "feedback": fb, "debrief": d, "sources": r.get("sources", []), "device": r.get("device"), "note": r.get("note"),
            "series": r.get("series") and {"dt": r["series"]["dt"], "hr": r["series"]["hr"]}, "cap": (s or {}).get("hr_cap")}


def _round(x):
    return None if x is None else round(x)


def metrics(c, stop=None):
    """Every number the app tracks: a plain verdict first, then the value, its normal range, its history and how it is worked out."""
    t, lim, p, w, srpe, now = c.today, c.limits, c.profile, c.weeks(), c.srpe(), c.load_now()
    old, r, this = c.s.wellness(add_days(t, -80)), c.recovery(), this_week(c)
    days, row = [add_days(t, -i) for i in range(41, -1, -1)], {d["date"]: d for d in old}
    line = lambda get: [{"date": d, "v": get(d)} for d in days]
    keys = [k for i in range(9, -1, -1) if (k := add_days(monday(t), -7 * i)) in w or k == monday(t)]
    weekly = lambda get: [{"date": k, "v": get(w.get(k) or {}), "now": k == monday(t)} for k in keys]
    season, share = {x["week"]: x["km"] for x in c.s.get("season", [])}, lambda x: round(100 * x["split"][0] / sum(x["split"])) if sum(x.get("split") or [0]) else None
    sleep = [d["sleep_min"] for d in old if d.get("sleep_min") and add_days(t, -28) <= d["date"] < t]
    usual, base, low, rb, up = round(sum(sleep) / len(sleep)) if len(sleep) >= 7 else None, r["hrv_base"], r["hrv_low"], r["rhr_base"], lim["rhr_delta"]
    easy, band, lack = calc.easy_share(w, t) if rules.hr_known(p) else None, rules.easy_band(p, c.phase()), ("Not enough data", "none")
    day_sleep, gap = r["sleep_min"], r["sleep_min"] and usual and r["sleep_min"] - usual
    ramp = now.get("ramp")
    out = [
        {"key": "recovery", "group": "Body", "name": "Recovery", "value": None if stop else _round(r["score"]), "unit": "of 100",
         "status": ("On hold", "stop") if stop else {"go": ("Ready for the plan", "ok"), "watch": ("One signal is low", "warn"), "easy": ("Keep it easy", "warn"), "unknown": lack}[r["state"]],
         "range": f"Your normal is 75. Above {lim['recovery_go']:g} is go.", "band": [lim["recovery_go"], 100], "scale": [30, 100], "shade": "Shaded means go.",
         "series": line(lambda d: _round(calc.recovery([x for x in old if x["date"] <= d], d, p, lim)["score"])),
         "means": "How rested your body looks today, from your heart rate and its variability. How you feel still counts more.",
         "how": f"75 is your baseline. HRV at the low end of your normal takes {lim['recovery_hrv_cost']:g} points off, and so does a resting heart rate {up:g} above normal. It's a guide and hasn't been validated."},
        {"key": "sleep", "group": "Body", "name": "Sleep", "value": hm(day_sleep) if day_sleep else None, "unit": "", "status": lack if not day_sleep else ("Last night", "ok") if gap is None or gap is False else ("Shorter than usual", "warn") if gap < -45 else ("Longer than usual", "ok") if gap > 45 else ("About your usual", "ok"),
         "range": f"You usually sleep {hm(usual)}." if usual else "I need a week of nights to know your usual.", "fmt": "min", "series": line(lambda d: (row.get(d) or {}).get("sleep_min")), "avg": usual,
         "means": "Sleep is where training turns into fitness. One short night is fine. Several in a row make hard sessions a poor idea.",
         "how": "Last night from your watch, against your average of the last 4 weeks." + (f" Your watch scored it {r['sleep_score']:g} of 100." if r["sleep_score"] else "")},
        {"key": "hrv", "group": "Body", "name": "HRV", "value": r["hrv7"], "unit": "ms", "status": lack if not (r["hrv7"] and low) else ("Normal for you", "ok") if r["hrv7"] >= low else ("Below your normal", "warn"),
         "range": f"Your normal is {low:g} to {round(2 * base - low, 1):g} ms." if base and low else "I need two weeks of nights to know your normal.", "band": [low, round(2 * base - low, 1)] if base and low else None, "shade": "Shaded is your normal.",
         "series": line(lambda d: (row.get(d) or {}).get("hrv")), "means": "The small differences between your heartbeats. A clear drop for days often means your body is still busy recovering.",
         "how": "The large number is your 7-day average. Single days jump around, so I judge the average."},
        {"key": "rhr", "group": "Body", "name": "Resting HR", "value": r["rhr7"], "unit": "bpm", "status": lack if not (r["rhr7"] and rb) else ("Raised", "warn") if r["rhr7"] - rb >= up else ("Normal for you", "ok"),
         "range": f"Your normal is {rb:g} bpm. {up:g} above it is a warning." if rb else "I need a week of nights to know your normal.", "band": [round(rb - up, 1), round(rb + up, 1)] if rb else None, "shade": "Shaded is your normal.",
         "series": line(lambda d: (row.get(d) or {}).get("rhr")), "means": "When this climbs and stays up, you may be tired, stressed or getting sick.", "how": "The large number is your 7-day average."},
        {"key": "distance", "group": "Training", "name": "Distance", "value": this["done"], "unit": "km", "status": (f"of {this['km']:g} km this week", "none") if this["km"] > this["done"] else ("This week", "none"),
         "range": f"A normal step up is {lim['week_up_normal']:g}% a week, and {lim['week_up_max']:g}% is the most.", "bars": True, "series": [{**x, "target": season.get(x["date"])} for x in weekly(lambda x: x.get("km") or 0)],
         "means": "Steady weeks beat big ones. Every third or fourth week should be lighter, so the work can sink in.", "how": "All your runs, Monday to Sunday. The line across a bar is the season plan."},
        {"key": "easy", "group": "Training", "name": "Easy running", "value": easy, "unit": "%", "status": lack if easy is None else ("Too much hard running", "warn") if easy < band[0] else ("Mostly easy, as it should be", "ok") if easy <= band[1] else ("Room for a little more quality", "none"),
         "range": f"{c.phase()} usually sits at {band[0]} to {band[1]}%.", "band": list(band), "shade": "Shaded is the usual range for this phase.", "bars": True, "scale": [0, 100], "series": weekly(share), "means": "Most of your running should let you speak in full sentences. That's what makes the hard days work.",
         "how": f"The share of your time at or below {lim['easy_top']:g}% of threshold heart rate, over the last 3 weeks."},
        {"key": "fitness", "group": "Training", "name": "Fitness", "value": now.get("fitness"), "unit": "", "status": lack if not now.get("fitness") else ("Rising too fast", "warn") if (ramp or 0) > lim["ramp_max"] else ("Building", "ok") if (ramp or 0) >= 0.5 else ("Easing off", "none") if (ramp or 0) <= -0.5 else ("Holding steady", "ok"),
         "range": (f"{'Up' if ramp >= 0 else 'Down'} {abs(ramp):g} in a week. More than {lim['ramp_max']:g} is too fast." if ramp is not None else "") + (f" Form is {now['form_pct']}% of fitness." if now.get("form_pct") is not None else ""),
         "series": line(lambda d: (v := (row.get(d) or {}).get("ctl")) and round(v, 1)), "means": "A slow average of the training you've absorbed. The direction matters more than the number.",
         "how": f"A 42-day average of training load, from Intervals.icu. Form is fitness minus recent fatigue. Below {lim['form_min']:g}% I'd back off."},
        {"key": "effort", "group": "Training", "name": "Effort", "value": srpe["load"] or None, "unit": "in 7 days", "status": (f"{srpe['runs_without_rpe']} without a rating", "warn") if srpe["runs_without_rpe"] else ("Every day looks the same", "warn") if (srpe["monotony"] or 0) > lim["monotony_max"] else ("Good mix of days", "ok") if srpe["monotony"] else lack,
         "range": f"Monotony {srpe['monotony']:g}, strain {srpe['strain']:g}." if srpe["monotony"] and not srpe["runs_without_rpe"] else "Rate your runs, and I can add them up.", "bars": True, "series": weekly(lambda x: x.get("srpe") if not x.get("rpe_missing") else None),
         "means": "How hard the week felt to you, not to your watch.", "how": "Minutes times your 1 to 10 rating for each run. Monotony shows how alike your days are, and strain is load times monotony."},
    ]
    if stop and stop["kind"] == "hold":  # a green tick beside a medical stop would be false comfort
        out = [{**m, "status": ("On hold", "none")} for m in out]
    if p.get("goal"):  # a goal plan shows only what this runner has data for: no empty charts
        if p["goal"]["kind"] == "start":
            out = [{**m, "name": "Time on your feet", "value": this["done_min"], "unit": "min", "status": (f"of {this['minutes']:g} min this week", "none"), "range": "", "series": [{**x, "v": round((w.get(x["date"]) or {}).get("minutes") or 0), "target": None} for x in m["series"]],
                    "means": "Minutes count, not distance or speed. A little more, most weeks, is all it takes.", "how": "All your runs with their walking parts, Monday to Sunday."} if m["key"] == "distance" else m for m in out if m["key"] in ("distance", "sleep", "effort")]
        else:
            out = [m for m in out if m["key"] != "easy" or rules.hr_known(p)]
        out = [m for m in out if any(x.get("v") for x in m["series"])]
    return [{**m, "status": m["status"][0], "tone": m["status"][1]} for m in out]


def trends(c):
    flags, stop = c.history_flags() + c.standing_flags(), stopped(c)
    return {"lead": f"{stop['title']} {stop['text']}" if stop else flags[0]["title"] + "." if flags else "Nothing here worries me." if c.s.runs() or c.recovery()["score"] is not None else "No data yet.",
            "stop": stop, "flags": flags, "metrics": metrics(c, stop), "tests": c.s.notes("test")[:5]}


# ---------------------------------------------------------------- miles
OWN = {"words", "said", "note_own", "units", "id", "examples", "quote", "source"}  # the runner's own words stay as they were typed
KM_KEYS = {"km", "long", "long_km", "done", "plan", "target"}


SEP = r"(?:[–-]| / | → | then | to )"  # one unit after a list of numbers counts for all of them
PACES = re.compile(rf"(\d+:\d\d(?:{SEP}\d+:\d\d)*) per km\b")
KMS = re.compile(rf"(?<![\d.:])(\d+(?:\.\d+)?(?:{SEP}\d+(?:\.\d+)?)*) km\b")


def mi_pace(x):
    return re.sub(r"(\d+):(\d\d)", lambda m: pace(int(m[1]) * 60 + int(m[2]), 0.621371), x)


def miles(x, key=None, inside=None):
    """The same answer in miles. Everything is stored, planned and checked in km, and only this last step changes it."""
    if isinstance(x, dict):
        if x.get("role") == "me":
            return x
        dist = x.get("unit") == "km" or "km" in x or "phase" in x
        out = {k: miles(v, k, dist) if k not in OWN else v for k, v in x.items()}
        return {**out, "unit": "mi", **({"value": to_mi(x["value"])} if isinstance(x.get("value"), (int, float)) else {}), "series": [{**p, "v": to_mi(p.get("v")), **({"target": to_mi(p["target"])} if p.get("target") else {})} for p in x.get("series", [])]} if x.get("unit") == "km" and "series" in x else out
    if isinstance(x, list):
        return [miles(v, key, inside) for v in x]
    if isinstance(x, str):
        if key in ("pace", "pace_per_km"):
            return mi_pace(x)
        x = PACES.sub(lambda m: mi_pace(m[1]) + " per mile", x)
        return KMS.sub(lambda m: re.sub(r"\d+(?:\.\d+)?", lambda n: f"{to_mi(float(n[0])):g}", m[1]) + " mi", x)
    if inside and key in KM_KEYS and isinstance(x, (int, float)) and not isinstance(x, bool):
        return to_mi(x)
    return x


def to_mi(x):
    return x if x is None else round(x * 0.621371, 1)
