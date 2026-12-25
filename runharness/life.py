"""What happens to a goal plan when real life happens: missed runs, holidays, new days, a new goal, race day.

Every change is a rebuild from today, from what was really run. The same builder and the same judge as for a new plan, so a
change can never sneak past a limit. Lost km are never added back.
"""
import re

from . import calc, feedback, plan, planner, rules
from .calc import D, add_days, hm, monday
from .plan import WD, day_name
from .store import new_id
from .workout import REP_KINDS, RUN_KINDS, is_hard

SEASON = ("week", "phase", "km", "minutes", "long_km", "long_min", "down", "race", "left", "usual", "stage", "off")
AWAY = {"none": "no running", "easy": "easy running only", "normal": "running as normal"}


def first_monday(c):
    """A plan starts this week on a Monday or Tuesday when nothing was run yet, otherwise next Monday."""
    m = monday(c.today)
    return m if D(c.today).weekday() <= 1 and not (c.weeks().get(m) or {}).get("km") else add_days(m, 7)


def joined(c, past):
    """What the week in which somebody in training joins probably looks like: their level, without one runaway week."""
    done = c.weeks(past)
    top = {k: sorted((done[w][k] for w in past), reverse=True) for k in ("km", "minutes")}
    return {"week": monday(c.today), **{k: round(min(v[0], 1.12 * v[1]), 1) for k, v in top.items()}}


def base(c, start, p, said=None, past=None, mid=False):
    """The baseline, counting the current week as it will probably end. `past`: weeks the runner filled in. `mid`: in training already."""
    done, m = c.weeks(past, usual=True), monday(c.today)
    if start > m and (now := c.history(include_planned=True).get(m)):
        done = {**done, m: {**(done.get(m) or {}), **now, "longest_km": max((done.get(m) or {}).get("longest_km") or 0, max([s["km"] for s in c.s.sessions(c.today, add_days(m, 6)) if s["status"] == "planned" and s["kind"] in RUN_KINDS and s["kind"] != "race"] or [0]))}}
    if past and start > m:
        done = {**done, m: {**(done.get(m) or {}), **{k: max((done.get(m) or {}).get(k) or 0, v) for k, v in joined(c, past).items() if k != "week"}}}
    return planner.baseline(done, c.today, start, p.get("easy_pace_secs") or planner.EASY_PACE[p["level"]], said, mid=bool(mid or c.s.get("season") and c.profile.get("goal")))


# ---------------------------------------------------------------- saving a plan
def install(c, p, weeks, why):
    """Make this the plan: profile, outline and every session. The calendar follows in `push`, 28 days ahead."""
    old = c.s.get("profile", {}).get("goal") or ({"kind": "race", **c.profile["race"]} if c.profile.get("race") else None)
    g, start = p["goal"], max(weeks[0]["week"], c.today)
    if old and {k: old.get(k) for k in ("kind", "km", "date", "name")} != {k: g.get(k) for k in ("kind", "km", "date", "name")}:
        c.s.add_note("goal", {"goal": old, "until": c.today, "next": g})
    race = {"name": g.get("name") or planner.race_name(g["km"])[0].upper() + planner.race_name(g["km"])[1:], "date": g["date"], "km": g["km"]} if g["kind"] in ("race", "start") and g.get("date") else None
    keep = {k: v for k, v in p.items() if k in c.s.get("profile", {}) or v != plan.PROFILE.get(k)}
    c.s.set("profile", {**c.s.get("profile", {}), **keep, "race": race, "goals": {"A": hms(g["secs"])} if g.get("secs") else {}, "onboarded": True})
    past = [w for w in c.s.get("season", []) if w["week"] < weeks[0]["week"]]
    c.s.set("season", past + [{k: w[k] for k in SEASON if k in w} for w in weeks])
    save_sessions(c, [s for w in weeks for s in w["sessions"]], start, None, why)
    for s in c.s.sessions(start, "9999"):  # workouts another app put on the calendar would count twice. They are hidden here and stay there
        if s["origin"] == "calendar" and s["status"] == "planned" and s["kind"] in RUN_KINDS and s["kind"] != "race":
            c.s.put_session({**s, "status": "dropped", "why": "your RunHarness plan covers this day"})
    for x in c.s.proposals("pending"):
        if x["kind"] in ("week", "plan", "change"):
            c.s.put_proposal({**x, "status": "replaced"})


def save_sessions(c, new, first, last, why):
    """Swap the planned sessions from `first` to `last`. Same day keeps the same id, so a calendar entry is updated, not doubled."""
    free = [s for s in c.s.sessions(first, last or "9999") if s["status"] == "planned" and s["origin"] == "runharness" and s["kind"] not in ("test_lt1", "test_tt")]
    for s in new:
        if s["date"] < first or last and s["date"] > last:
            continue
        same = next((x for x in free if x["date"] == s["date"] and (x["kind"] == "strength") == (s["kind"] == "strength")), None)
        if same:
            free.remove(same)
            s = {**s, "id": same["id"], "event_id": same.get("event_id"), "sync": "local"}
        elif c.s.session(s["id"]):  # ids belong to one saved plan
            s = {**s, "id": new_id()}
        c.s.put_session(s)
    for s in free:
        c.s.put_session({**s, "status": "dropped", "why": why})


def hms(secs):
    return f"{secs // 3600}:{secs % 3600 // 60:02d}:{secs % 60:02d}"


# ---------------------------------------------------------------- building again from today
def rebuild(c, now=True, **changes):
    """(profile, base, start, plan) for the rest of the goal, from what was really run. `now` may still change this week, on a Monday."""
    p = {**c.profile, **changes}
    g, season = dict(p["goal"]), c.s.get("season", [])
    m = monday(c.today)
    start = m if now and D(c.today).weekday() == 0 else add_days(m, 7)
    if g["kind"] == "start":  # carry on from the last step that was really done
        rows = [w for w in season if w["week"] < start and w.get("stage") is not None]
        done = [w for w in rows if sum(s["status"] == "done" or s["status"] == "planned" and s["date"] >= c.today for s in c.s.sessions(w["week"], add_days(w["week"], 6)) if s["kind"] == "runwalk") >= 2]
        if done:
            g["stage"] = min(done[-1]["stage"] + 1, len(planner.STAGES) - 1)
        elif rows:
            g["stage"] = rows[-1]["stage"]
    p["goal"] = g
    if g["kind"] in ("race", "start") and g.get("date") and start > g["date"]:
        return p, None, start, {"ok": False, "why": "Your race is this week, so there is no week left to plan before it. Ask me again after the race."}
    last = next((w for w in season if w["week"] == add_days(start, -7)), None)
    if p.get("targets") and "targets" not in changes and last and last["km"] and not last.get("off") and ((c.history(include_planned=True).get(last["week"]) or {}).get("km") or 0) < .7 * last["km"]:
        p["targets"] = {}  # a week set before an illness or a break is no longer what they said yes to
    b = base(c, start, p, said=c.profile.get("start_km"))
    if b["source"] != "data" and season:  # no data at all: go by the plan as it stands
        row = next((w for w in reversed(season) if w["week"] < start and w["km"] and not w["down"]), None)
        if row:
            b.update(km=row["km"], minutes=row["minutes"], longest_km=max(w["long_km"] for w in season if w["week"] < start), usual_km=row["km"], history={w["week"]: {"km": w["km"], "minutes": w["minutes"], "hard_min": 0} for w in season if w["week"] < start})
    past = [w["down"] for w in season if w["week"] < start]
    since = next((i for i, down in enumerate(reversed(past)) if down), len(past))
    if past or not g.get("trained"):  # somebody who just joined has no plan weeks behind them, only their own
        b["since_down"] = min(b["since_down"], since) if b["source"] == "data" else since  # lighter weeks stay where the plan had them
    index = (D(start) - D(g["since"])).days // 7 if g.get("since") else 0
    return p, b, start, planner.propose(p, b, start, c.limits, first_index=max(index, 0))


def coming_rows(c, start, r):
    """Old and new weeks side by side, for as long as both exist."""
    old = {w["week"]: w for w in c.s.get("season", [])}
    return [(old[w["week"]], w) for w in r["weeks"] if w["week"] in old and w["week"] >= start]


def compare(c, p, start, r):
    """Before and after in a few rows, only what really changed."""
    old, pairs = c.profile, coming_rows(c, start, r)
    unit = "minutes" if p["goal"]["kind"] == "start" else "km"
    fmt = lambda w, k="": f"{w[k + 'minutes' if not k else 'long_min']} min" if unit == "minutes" else f"{w[k + 'km' if not k else 'long_km']:.0f} km"
    rows = [["Goal", planner.goal_line(old["goal"]) if old.get("goal") else (old.get("race") or {}).get("name") or "None", planner.goal_line(p["goal"])]]
    if old["days"] != p["days"]:
        rows.append(["Running days", ", ".join(old["days"]), ", ".join(p["days"])])
    if old.get("max_min") != p.get("max_min"):
        rows.append(["Time on a normal day", f"{old['max_min']} min" if old.get("max_min") else "No limit", f"{p['max_min']} min" if p.get("max_min") else "No limit"])
    before = [w for w in c.s.get("season", []) if w["week"] >= start and not w["race"]]
    after = [w for w in r["weeks"] if not w["race"]]
    if off := [(a, b) for a, b in pairs if bool(b.get("off")) != bool(a.get("off")) or [x for x in p.get("away") or [] if x not in (old.get("away") or []) and x["from"] <= add_days(b["week"], 6) and x["to"] >= b["week"]] or [x for x in p["goal"].get("tuneups") or [] if x not in ((old.get("goal") or {}).get("tuneups") or []) and b["week"] <= x["date"] <= add_days(b["week"], 6)]]:
        rows += [[f"Week of {D(b['week']).day} {D(b['week']):%B}", fmt(a) if a["km"] else "No running", fmt(b) if b["km"] else "No running"] for a, b in off[:3]]
    elif pairs:
        rows.append(["Next week", fmt(pairs[0][0]) if pairs[0][0].get("minutes") is not None or unit == "km" else "", fmt(pairs[0][1])])
    if before and after:
        rows += [["Biggest week", fmt(max(before, key=lambda w: w["km"])), fmt(max(after, key=lambda w: w["km"]))], ["Longest run", f"{max(w['long_km'] for w in before):.0f} km", f"{max(w['long_km'] for w in after):.0f} km"]]
    if before and after and p["goal"]["kind"] in ("start", "comeback") and before[-1]["week"] != after[-1]["week"]:
        rows.append(["The plan ends", *(f"Week of {D(w['week']).day} {D(w['week']):%B}" for w in (before[-1], after[-1]))])
    return [x for x in rows if x[1] != x[2]]


def compare_goal(c, old, r):
    return compare(c, {**r["profile"]}, r["start"], r)


def replan(c, reason, ask=True, title="", **changes):
    """Rebuild the rest of the plan. `ask` shows before and after and waits. Without it, the change happens and is told."""
    p, _, start, r = rebuild(c, now=not ask, **changes)  # what the runner asks for starts next week, so this week stays as they know it
    if not r["ok"]:
        return {"ok": False, "why": r["why"], "better": r.get("better"), "other": r.get("other")}
    if r.get("short") and ("peak_km" in changes or "peak_long" in changes) and not changes.get("peak_sure"):
        return {"ok": False, "ask": too_steep(r)}
    if r.get("short") and changes.get("peak_sure"):
        reason += " With your days and your time it gets as far as " + " and ".join(f"{v[1]:.0f} km {'a week' if k == 'km' else 'for the longest run'}" for k, v in r["short"].items()) + "."
    rows = compare(c, r["profile"], start, r)
    if not ask:
        pairs = coming_rows(c, start, r)
        install(c, r["profile"], r["weeks"], reason)
        return {"ok": True, "rows": rows, "next": pairs[0] if pairs else (None, r["weeks"][0])}
    if "dials" in changes and not rows and changes["dials"]["difficulty"] == c.profile["dials"]["difficulty"]:
        return {"ok": False, "why": "That changes nothing right now: your days, your time or the safe limits already decide how much fits. Another running day or more time on a day would make room."}
    two = [s for w in r["weeks"][:2] for s in w["sessions"]]
    before = {(s["date"], s["kind"] == "strength"): s for s in c.s.sessions(start, add_days(start, 13)) if s["status"] == "planned"}
    after = {(s["date"], s["kind"] == "strength"): s for s in two}
    changes_ = [{"date": k[0], "before": before.get(k), "after": after.get(k)} for k in sorted(set(before) | set(after)) if (before.get(k) or {}).get("title") != (after.get(k) or {}).get("title")]
    for x in c.s.proposals("pending"):
        if x["kind"] == "plan":
            c.s.put_proposal({**x, "status": "replaced"})
    pr = c.s.put_proposal({"kind": "plan", "title": title or "Your plan from next week", "reason": reason, "changes": changes_, "flags": [], "rows": rows, "new_profile": r["profile"], "weeks": r["weeks"], "made": c.today})
    return {"ok": True, "proposal": pr["id"], "rows": rows}


def drop_workouts(c):
    """An offered workout is out of date once the runner asks for another one or isn't well."""
    for x in c.s.proposals("pending"):
        if x.get("workout"):
            c.s.put_proposal({**x, "status": "replaced"})


def say_replan(c, out, done, asked):
    """One way to tell the runner how a rebuild went."""
    if not out["ok"]:
        extra = f" I'd rather do this: {out['better']['label'][0].lower() + out['better']['label'][1:]}. {out['better']['why']}" if out.get("better") else ""
        return c.say(f"{out['why']}{extra} Start again from Plan if you want to change the goal.", kind="note")
    c.say(asked if out.get("proposal") else done, kind="proposal" if out.get("proposal") else "note", **({"proposal": out["proposal"]} if out.get("proposal") else {}))


# ---------------------------------------------------------------- missed runs
def missed_now(c):
    """Planned runs of the last week that didn't happen, oldest first."""
    return [s for s in c.s.sessions(add_days(c.today, -7), c.today) if s["kind"] in RUN_KINDS and s["kind"] != "race" and (s["status"] == "missed" and not s.get("settled") or s["status"] == "planned" and s["date"] < c.today)]


WHY = (("sick", r"\bsick\b|\bill\b|\bcold\b|\bflu\b|\bfever\b|\bcovid\b|\bthroat\b|\bstomach\b"), ("pain", r"\bpain\b|\bhurt\w*|\binjur\w+|\bsore\b|\bniggle"), ("tired", r"\btired\b|\bexhaust\w+|\bslept\b|\bsleep\b|\bno energy\b"),
       ("heat", r"\bhot\b|\bheat\b|\bhumid\b"), ("life", r"\bbus(?:y|ier)\b|\blife\b|\bwork\b|\btravel\w*|\bfamily\b|\bkids?\b|\btime\b|\bmotivat\w+|\bfeel like it\b|\bforgot\b|\bweather\b|\brain\w*"))
BELOW = r"\bfever\b|\bchest\b|\bstomach\b|\bbody ach\w*|\bflu\b|\bcovid\b|\bbelow\b|\bvomit\w*|\bdiarrh\w+"


def reason_in(text):
    t = text.lower()
    return next((k for k, pat in WHY if re.search(pat, t)), None)


ANSWERS = ((r"\bpains?\b|\bach(?:e|es|ing)\b|injur|hurt|\bsore|niggle|fractur", "If something hurts, stop and tell me the same day, so we can change the plan before it gets worse."),  # pain and illness first: no "short version" for those
           (r"\bsick|\bill\b|\billness|\bflu\b|\bfever", "If you're ill, don't run. Tell me, and I'll change the plan."),
           (r"motivat|feel like|lazy|bored|mood", "If you don't feel like running, go out for just ten minutes. If you still don't want to after that, walk home. Showing up counts."),
           (r"\btime\b|bus(?:y|ier)|\bwork|\bjob\b|\bkids?\b|famil|travel|\blife\b", "If the day fills up, run a short version. Even 15 easy minutes keep the habit."),
           (r"tired|sleep|energy|exhaust", "If you're worn out, run easy instead of hard. If it lasts more than a few days, tell me, and I'll make the week lighter."),
           (r"weather|\brain|\bheat\b|\bhot\b|\bcold\b|\bdark|snow|\bwind", "If the weather is bad, tell me. I'll move the run to a better day, or you can take it to a treadmill."))


def if_then(block):
    """The answer that is ready before the usual obstacle comes up, or None."""
    return next((a for pat, a in ANSWERS if re.search(pat, (block or "").lower())), None)


def settle_missed(c, why, lost):
    """After the reason is known: nothing is made up. When most of a week is gone, the coming weeks are rebuilt from what was run."""
    m = monday(c.today)
    week = [s for s in c.s.sessions(add_days(c.today, -7), add_days(c.today, -1)) if s["kind"] in RUN_KINDS]
    for s in lost:
        now = c.s.session(s["id"])
        if now["status"] in ("planned", "missed") and now["date"] < c.today:
            c.s.put_session({**now, "status": "missed", "settled": True, "why": why})
    total, ran = sum(s["km"] for s in week), sum(s["km"] for s in week if s["status"] == "done")
    if not c.profile.get("goal") or not total or ran > .6 * total:
        return
    out = replan(c, f"Missed runs: {why}", ask=False)
    if out["ok"] and out["next"][0]:
        a, b = out["next"]
        if abs(a["km"] - b["km"]) >= 1:
            when = "This week" if b["week"] == m else "Next week"
            c.say(f"I planned again from today, starting from what you really ran. {when} is {b['km']:.0f} km instead of {a['km']:.0f} km. The missed km stay missed: catching up is how people get hurt.", kind="note")
    elif not out["ok"]:
        say_replan(c, out, "", "")


# ---------------------------------------------------------------- holidays, busy weeks, days, races, single workouts
AWAY_WORDS = r"\bholiday|\bvacation|\btravel|\baway\b|\bbusy\b|\bno time\b|\bcan['’]?t run\b"


def span(first, last):
    return f"{D(first).day} {D(first):%B} to {D(last).day} {D(last):%B}"


def window(text, today):
    """Dates in a sentence like "holiday from 3 to 10 May" or "busy next week"."""
    from .start import MON, date_in
    t, m = text.lower(), monday(today)
    if r := re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)? ?(?:-|–|to|until|till) ?(\d{{1,2}})(?:st|nd|rd|th)? {MON}\b", t):
        a, b = date_in(f"{r[1]} {r[3]}", today)[0], date_in(f"{r[2]} {r[3]}", today)[0]
        return (a, b) if a and b and a <= b else None
    iso = re.findall(r"\b\d{4}-\d\d-\d\d\b", t)
    if len(iso) == 2 and iso[0] <= iso[1]:
        return iso[0], iso[1]
    named = [date_in(x[0], today)[0] for x in re.findall(rf"\b(\d{{1,2}}(?:st|nd|rd|th)? {MON})\b", t)]
    if len(named) == 2 and all(named) and named[0] <= named[1]:
        return named[0], named[1]
    if (r := re.search(rf"\b(first|second|third|last) week (?:of|in) {MON}\b", t)) and (one := date_in(f"1 {r[2]}", today)[0]):
        end = add_days(one[:8] + "28", 4)[:8] + "01"  # the first day of the month after
        a = add_days(end, -7) if r[1] == "last" else add_days(one, 7 * ("first", "second", "third").index(r[1]))
        return a, add_days(a, 6)
    n = re.search(r"\b(?:next|for) (two|three|2|3) weeks\b", t)
    if n:
        k = {"two": 2, "three": 3}.get(n[1]) or int(n[1])
        return add_days(m, 7), add_days(m, 7 * k + 6)
    if "next week" in t:
        return add_days(m, 7), add_days(m, 13)
    if re.search(r"\bthis week\b|\brest of the week\b", t):
        return today, add_days(m, 6)
    return None


def away(c, first, last, mode):
    """Time off, easy only, or normal. The weeks around it are shaped to fit, and the runner sees them first."""
    if not (c.today <= last <= add_days(c.today, 365) and first <= last and (D(last) - D(first)).days <= 60 and mode in AWAY):
        return {"ok": False, "why": "Give me a first and a last day, at most two months apart."}
    if not c.profile.get("goal"):
        return {"ok": False, "why": "I can only shape the weeks of a plan that I built. Choose a goal in Plan first."}
    kept = [a for a in c.profile.get("away") or [] if a["to"] >= c.today and (a["to"] < first or a["from"] > last)]
    m = monday(c.today)
    now = [s for s in c.s.sessions(max(first, c.today), min(last, add_days(m, 6))) if s["status"] == "planned" and s["kind"] in RUN_KINDS] if mode != "normal" else []
    out = replan(c, f"{day_name(first)} {D(first).day} {D(first):%B} to {day_name(last)} {D(last).day} {D(last):%B}: {AWAY[mode]}. I shape the weeks around it and don't add the km back later.", title=f"{AWAY[mode][0].upper() + AWAY[mode][1:]}, {D(first).day} {D(first):%b} to {D(last).day} {D(last):%b}", away=kept + [{"from": first, "to": last, "mode": mode}])
    if out["ok"] and now:  # the rest of this week changes too
        p = c.s.proposal(out["proposal"])
        p["changes"] = [{"date": s["date"], "before": s, "after": None if mode == "none" else c.reshape(s, kind="easy", minutes=min(s["minutes"], 45))} for s in now if mode == "none" or is_hard(s) or s["minutes"] > 45] + p["changes"]
        p["this_week"] = True
        c.s.put_proposal(p)
    return out


def approve(c, p):
    """The runner said yes to a rebuilt plan. It is judged again, because days may have passed."""
    if p["made"] != c.today and monday(p["made"]) != monday(c.today):
        return "This is from another week. Ask me again and I'll build it from today."
    if c.s.get("pain_hold"):
        return "The pain comes first. We can change the plan when it's gone."
    if p.get("this_week"):
        c.apply([x for x in p["changes"] if x["date"] < p["weeks"][0]["week"]], p["title"])
    install(c, p["new_profile"], p["weeks"], p["title"])


def tuneup(c, km, day, name=""):
    g = c.profile.get("goal")
    if not g or g["kind"] != "race":
        return {"ok": False, "why": "A smaller race needs a bigger race to sit in. Without one, make it your goal in Plan."}
    if day < add_days(monday(c.today), 7):
        return {"ok": False, "why": "This week is already set. A smaller race works from next week on."}
    if day > add_days(g["date"], -10):
        return {"ok": False, "why": f"It has to be at least 10 days before {planner.race_name(g['km'])} day, so that you're fresh for the big one."}
    if km > g["km"]:
        return {"ok": False, "why": "That one is longer than your main race. Then it should be the goal."}
    old = [t for t in g.get("tuneups") or [] if t["date"] != day and t["date"] >= c.today]
    return replan(c, f"{name or planner.race_name(km)} on {planner.long_name(day)}. That week gets lighter, and the week after starts easy.", title=f"Add {name or 'a ' + planner.race_name(km)}", goal={**g, "tuneups": sorted(old + [{"km": km, "date": day, "name": name}], key=lambda t: t["date"])})


def workout_now(c, minutes, state):
    """One workout for right now. It can only replace today's session with something as easy or easier, or fill an empty day gently."""
    t = c.today
    if c.s.get("hold"):
        return c.remind_stop()
    if c.s.get("pain_hold"):
        return c.say(c.hold_line(), kind="note")
    full, near = False, [s for s in c.s.sessions(add_days(t, -1), add_days(t, 1)) if s["status"] in ("planned", "done") and is_hard(s) and s["date"] != t] + [s for s in c.s.sessions(add_days(t, 1), add_days(t, 1)) if s["kind"] in ("long", "race") and s["status"] == "planned"]
    today = next((s for s in c.s.sessions(t, t) if s["kind"] in RUN_KINDS and s["status"] in ("planned", "done")), None)
    if today and today["status"] == "done":
        return c.say("You already ran today. That's enough: rest is when it sinks in.", kind="answer")
    calm = state == "tired" or bool(c.in_force()) or c.recovery()["state"] == "easy"
    longest = max([r["km"] or 0 for r in c.s.runs(add_days(t, -30))] or [0]) * (c.profile["easy_pace_secs"] or 400) / 60
    s = planner.single(c.profile, c.limits, t, minutes, "tired" if calm else state, bool(near) or c.weeks_hard(t) >= planner.most_hard(planner.ready({**c.profile, "goal": c.profile.get("goal") or {"kind": "race", "km": 42.2}})), longest)
    if today and is_hard(today) is False and today["minutes"] < s["minutes"] and calm:
        s = c.reshape(today, kind="recovery", minutes=today["minutes"])
    if today:
        s = {**s, "id": today["id"], "event_id": today.get("event_id"), "sync": today["sync"]}
    elif [f for f in c.check_week(monday(t), [s] + [x for x in c.coming((D(add_days(monday(t), 6)) - D(t)).days)]) if f["level"] == "block"]:
        if minutes > 25 or not calm:
            full = True
            s = c.make(t, "runwalk" if c.profile["level"] == "starting" else "recovery", 20, 3 if c.profile["level"] == "starting" else 0, 2 if c.profile["level"] == "starting" else 0, 2 if c.profile["level"] == "starting" else 0)
    drop_workouts(c)
    p = c.s.put_proposal({"kind": "change", "workout": True, "title": f"{s['title']} today", "reason": s["intent"], "changes": [{"date": t, "before": today, "after": s}], "flags": []})
    why = "Your week is already full, so this one is short and easy. More would take from the runs that matter." if full and not calm else "Tired legs get an easy one. It still counts." if state == "tired" else "Your body asks for easy today, so this one stays easy." if calm else "There is a hard day or a long run next to today, so this one stays easy." if state == "fresh" and not is_hard(s) and near else "This fits your time and your week."
    c.say(f"{s['title']}. {why}", kind="proposal", proposal=p["id"])


def feel(c, how):
    """Too easy or too hard. One tap is noted. Only a pattern changes the plan."""
    if not c.profile.get("goal"):
        return c.say("Noted. We'll look at it in the weekly review.", kind="answer")
    c.s.add_note("feel", {"date": c.today, "how": how})
    said = [n for n in c.s.notes("feel") if n["date"] >= add_days(c.today, -14)]
    runs = [((c.s.session(r.get("session_id") or "") or {}).get("kind") or "easy", (c.s.feedback(r["id"]) or {}).get("rpe"), any(f["key"] in ("too_hard", "kick", "over_cap") for f in (c.s.debrief(r["id"]) or {}).get("flags") or [])) for r in reversed(c.s.runs(add_days(c.today, -21)))]
    seen, days = planner.pattern(runs), {n["date"] for n in said if n["how"] == how}
    if not (seen == how or len(days) >= 3 and seen in (None, how)):
        n = sum(1 for _, rpe, _ in runs if rpe)
        return c.say(("Thanks, noted. " if how == "hard" else "Good to hear, noted. ") + (f"Your last {min(n, 6)} ratings don't show a pattern yet, so the plan stays. " if n >= 4 else "One run isn't a pattern, so the plan stays for now. ")
                     + ("If the next one feels like this too, tell me again. Today you can always slow down or stop early." if how == "hard" else "Keep the easy days easy, even when they feel too easy."), kind="answer")
    adjust(c, how)


def adjust(c, how):
    """Turn one dial by one step, inside the limits, and show it first."""
    d = {"volume": 0, "difficulty": 0, **c.profile["dials"]}
    down = how == "hard"
    key = "difficulty" if d["difficulty"] > -2 and down or not down and d["difficulty"] < 2 else "volume"
    new = {**d, key: max(-2, min(2, d[key] + (-1 if down else 1)))}
    if new == d:
        return c.say("The dials are at their end already. Let's look at the goal itself in Plan.", kind="note")
    out = replan(c, f"Your last runs felt {'harder' if down else 'easier'} than they should, more than once. So I'd turn {key} {'down' if down else 'up'} one step.", title=f"A little {'less' if down else 'more'} {'demanding' if key == 'difficulty' else 'running'}", dials=new)
    say_replan(c, out, "", "That's a pattern now, not one bad day. Have a look at this:" if down else "That's a pattern now, not one good day. Have a look at this:")


def watch_pattern(c):
    """After each debrief: speak up when the last runs together show it, at most once in ten days."""
    if not c.profile.get("goal") or c.s.proposals("pending") or (c.s.get("adjusted") or "") > add_days(c.today, -10):
        return
    runs = [((c.s.session(r.get("session_id") or "") or {}).get("kind") or "easy", (c.s.feedback(r["id"]) or {}).get("rpe"), False) for r in reversed(c.s.runs(add_days(c.today, -21)))]
    if seen := planner.pattern(runs):
        c.s.set("adjusted", c.today)
        adjust(c, seen)


# ---------------------------------------------------------------- the runner's own numbers
def too_steep(r):
    """A peak that safe steps don't reach: what they get, what it would take, and the risk."""
    km, long = (r["short"].get(k) for k in ("km", "long"))
    got = " and ".join(x for x in (km and f"{km[1]:.0f} km a week", long and f"a longest run of {long[1]:.0f} km") if x)
    want = " and ".join(x for x in (km and f"{km[0]:g} km a week", long and f"a longest run of {long[0]:g} km") if x)
    return {"title": "That carries a risk", "why": f"In safe steps, and with your days and your time, this plan reaches {got}. You asked for {want}.", "risk": rules.RISK["week_km" if km else "long_spike"],
            "advice": f"I'd go for {got}. If it feels easy in a few weeks, you can add more.", "safe": {"km": km and int(km[1]), "long": long and int(long[1])}}


def peak(c, km=None, long=None, sure=False, safe=False):
    """The most km a week, and the longest run, that the plan builds up to."""
    g = c.profile.get("goal")
    if not g or g["kind"] in ("start", "recover"):
        return {"ok": False, "why": "This plan goes by minutes or by recovery, so it has no weekly target." if g else "This works on a plan that I built from a goal. Choose one in Plan first."}
    if km and not 5 <= km <= 250 or long and not 3 <= long <= 60 or km and long and long > km or not (km or long):
        return {"ok": False, "why": "Pick a week from 5 to 250 km, and a longest run of at most 60 km that fits into it."}
    now = {"peak_km": km or c.profile.get("peak_km"), "peak_long": long or c.profile.get("peak_long")}
    want = " and ".join(x for x in (km and f"up to {km:g} km a week", long and f"a longest run of {long:g} km") if x)
    out = replan(c, f"You asked for {want}." + (" That's faster than I'd build it, and you know the risk." if sure else ""), title=want[0].upper() + want[1:], **now, targets={}, **({"peak_sure": True} if sure else {}))
    if out.get("ask"):
        out["ask"].update(km=km, long=long)
    if safe and out.get("ask"):  # as far as safe steps go
        p, _, start, r = rebuild(c, now=False, **now, targets={})
        got = {k: int(v[1]) for k, v in (r.get("short") or {}).items()}
        return peak(c, got.get("km") or km, got.get("long") or long, safe=True)  # smaller every time, so this ends
    return out


def pain_first(c, sessions):
    """Why no run goes on these days until a question about pain is answered, or None."""
    run = [s for s in sessions if s["kind"] in RUN_KINDS]
    if run and (h := c.s.get("pain_hold")) and h["until"] < c.today:
        return f"The days off are done, but I don't know yet how the {h['where']} feels. Tell me on Today first."
    rest = {x["date"] for p in c.s.proposals("pending") if p["kind"] == "pain" for x in p["changes"] if not x["after"]}
    s = next((s for s in run if s["date"] in rest), None)
    return s and f"I asked you to rest on {day_name(s['date'])} because of the pain. Answer that first."


def risks(c, changes):
    """(a stop that nobody can overrule or None, the warnings that this change adds)."""
    after, gone = [x["after"] for x in changes if x["after"]], {x["before"]["id"] for x in changes if x["before"]}
    if stop := c.hold_blocks(after):
        return stop[0]["evidence"], []
    if why := pain_first(c, after):
        return why, []
    out = []
    for wk in sorted({monday(x["date"]) for x in changes}):
        now = [s for s in c.s.sessions(wk, add_days(wk, 6)) if s["status"] in ("planned", "done")]
        new = [s for s in now if s["id"] not in gone] + [a for a in after if monday(a["date"]) == wk]
        bad = lambda xs: [f for f in c.check_week(wk, [s for s in xs if s["status"] == "planned"]) if f["level"] in ("block", "warn")]
        more = sum(s["minutes"] for s in new if s["kind"] in RUN_KINDS) > sum(s["minutes"] for s in now if s["kind"] in RUN_KINDS)
        seen = bad(now)
        out += [f for f in bad(new) if f["key"] not in {x["key"] for x in seen} or more and f["evidence"] not in {x["evidence"] for x in seen}]
    return None, sorted(out, key=lambda f: f["level"] != "block")


def warning(bad):
    return {"title": "That carries a risk", "why": f"{bad[0]['title']}. {bad[0]['evidence']}", "risk": rules.RISK.get(bad[0]["key"], "It goes past a limit that keeps most runners healthy.")}


def own(c, changes, title, sure=False, ask=False, better=None, keep=None):
    """A change the runner makes. Nothing in the way: it's done. A limit in the way: they see the risk and decide. A stop stays a stop.

    `ask` puts it in front of them as a before and after first, which is how it goes in chat. A brain can only ever ask.
    """
    stop, bad = risks(c, changes)
    if stop:
        return {"ok": False, "why": stop}
    if ask:
        drop_workouts(c)
        w = bad and warning(bad)
        pr = c.s.put_proposal({"kind": "change", "title": title, "reason": " ".join(x for x in (w["why"], w["risk"], better and better[0]) if x) if w else "Nothing stands in the way of this one.", "risk": bool(bad), "changes": changes, "flags": [], **({"keep": keep} if keep else {})})
        return {"ok": True, "proposal": pr["id"], "risk": bool(bad)}
    if bad and not sure:
        return {"ok": False, "ask": {**warning(bad), **({"advice": better[0], "better": better[1]} if better else {})}}
    left = c.apply(changes, "changed by you")
    if keep:
        keep_week(c, keep)
    return {"ok": True, "text": f"{title}." + (f" {left[0]['sync_error']}" if left else "")}


def keep_week(c, k):
    """Remember a week's own target, so a later rebuild respects it."""
    p = c.s.get("profile", {})
    if p.get("goal"):
        c.s.set("profile", {**p, "targets": {**{w: t for w, t in (p.get("targets") or {}).items() if w >= monday(c.today)}, k["week"]: {x: k[x] for x in ("km", "long", "from")}}})
    c.s.set("season", [{**w, "km": k["km"], **({"long_km": k["long"]} if k["long"] else {})} if w["week"] == k["week"] else w for w in c.s.get("season", [])])


SOFT = ("easy", "long", "recovery", "strides")


def week_target(c, wk, km, long=None, sure=False, ask=False):
    """This week or a later one gets the km the runner wants. The easy running and the long run stretch or shrink, and the hard sessions stay."""
    first, last = max(wk, c.today), add_days(wk, 6)
    todo = [s for s in c.s.sessions(first, last) if s["status"] == "planned" and s["kind"] in RUN_KINDS]
    soft = [s for s in todo if s["kind"] in SOFT]
    if (c.profile.get("goal") or {}).get("kind") == "start":
        return {"ok": False, "why": "This plan goes by minutes. Open a session to change its length."}
    if wk < monday(c.today) or not soft:
        return {"ok": False, "why": "There's no easy running left in that week to change. Add a run on a free day instead."}
    if not 3 <= km <= 250 or long and not 2 <= long <= min(km, 60):
        return {"ok": False, "why": "Pick a week from 3 to 250 km, with a longest run that fits into it."}
    done = (c.weeks().get(wk) or {}).get("km") or 0
    fixed = done + sum(s["km"] for s in todo if s not in soft and not s.get("main"))
    lead = max(soft, key=lambda s: (s["kind"] == "long", s["minutes"]))
    shaped = lambda s, share: c.reshape(s, minutes=max(15, 5 * round(s["minutes"] * share / 5)))

    def made(goal, lng):
        out = {}
        if lng:
            out[lead["id"]] = c.reshape(lead, minutes=max(15, 5 * round(lng * lead["minutes"] / max(lead["km"], 1) / 5)))
        rest = [s for s in soft if s["id"] not in out]
        need = goal - fixed - sum(s["km"] for s in out.values())
        share = max(need, 0) / max(sum(s["km"] for s in rest), .1)
        out.update({s["id"]: shaped(s, share) for s in rest})
        for _ in range(40):  # sessions come in steps of five minutes, so settle the last km one step at a time
            gap = goal - fixed - sum(s["km"] for s in out.values())
            ids = [s["id"] for s in rest if gap > 0 or out[s["id"]]["minutes"] > 15]
            if abs(gap) < .5 or not ids:
                break
            x = min(ids, key=lambda i: out[i]["minutes"] * (1 if gap > 0 else -1))
            out[x] = c.reshape(out[x], minutes=out[x]["minutes"] + (5 if gap > 0 else -5))
        return out

    new = made(km, long)
    total = round(fixed + sum(s["km"] for s in new.values()), 1)
    if abs(total - km) > max(3, .08 * km):
        return {"ok": False, "why": f"The closest I get is {total:g} km, because {fixed:g} km are already run or belong to a hard session. Change those first."}
    changes = lambda new_: [{"date": s["date"], "before": s, "after": new_[s["id"]]} for s in soft if new_[s["id"]]["minutes"] != s["minutes"]]
    if not changes(new):
        return {"ok": False, "why": f"That week already is about {total:g} km."}
    hist, better = c.history(include_planned=True), None
    name = "This week" if wk == monday(c.today) else "Next week" if wk == add_days(monday(c.today), 7) else f"The week of {D(wk).day} {D(wk):%B}"
    before = max([(hist.get(add_days(wk, -7 * i)) or {}).get("km") or next((w["km"] for w in c.s.get("season", []) if w["week"] == add_days(wk, -7 * i)), 0) for i in (1, 2)])
    if not sure and risks(c, changes(new))[1]:
        now = fixed + sum(s["km"] for s in soft)
        less = next((x for x in range(int(km) - 1, int(max(now, 3)), -1) if not risks(c, changes(made(x, None)))[1]), None)
        better = (f"I'd go to {less} km and see how you feel.", {"label": f"Make it {less} km", "km": less, "long": None}) if less else (f"I'd leave it at {now:.0f} km.", None)
    top = max(new.values(), key=lambda s: s["km"])
    return own(c, changes(new), f"{name} is about {total:g} km", sure, ask, better, {"week": wk, "km": total, "long": top["km"], "from": round(before, 1)})


CAN_BE = ("easy", "long", "recovery", "strides", "sub_t", "tempo", "intervals", "hills", "fartlek", "mp", "hm", "tenk", "strength")


def edit(c, b, sure=False, ask=False):
    """One session the way the runner wants it: another kind, length or repeats, a new one on a free day, or none."""
    s, t = c.s.session(str(b.get("id") or "")), c.today
    num = lambda k, lo, hi: b[k] if isinstance(b.get(k), (int, float)) and lo <= b[k] <= hi else None
    if s and (s["status"] != "planned" or s["date"] < t or s["kind"] == "race"):
        return {"ok": False, "why": "The race stays as it is." if s["kind"] == "race" else "That one is in the past, so there is nothing to change."}
    day = s["date"] if s else str(b.get("date") or "")
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", day) or not t <= day <= add_days(t, 365):
        return {"ok": False, "why": "Pick a day from today on."}
    if b.get("remove"):
        return own(c, [{"date": day, "before": s, "after": None}], f"{s['title']} on {day_name(day)} is off the plan", True, ask) if s else {"ok": False, "why": "There is nothing on that day."}
    kind = b.get("kind") or (s or {}).get("kind")
    if kind not in CAN_BE and kind != "runwalk":
        return {"ok": False, "why": "Pick what kind of session it should be."}
    easy = c.profile.get("easy_pace_secs") or 390
    km, reps, work, rest = num("km", 1, 80), num("reps", 1, 30), num("work_min", .25, 90), num("rest_min", 0, 20)
    minutes = num("minutes", 10, 480) or km and max(10, round(km * easy / 60))
    if kind in REP_KINDS or kind == "runwalk":
        if not (reps and work):
            return {"ok": False, "why": "Tell me how many repeats, and how long each one is."}
        new = plan.make(c.profile, c.limits, day, kind, 0, int(reps), work, rest if rest is not None else 2, ends=(s.get("shape") or {}).get("ends") if s and kind == s["kind"] else None)
    elif not minutes:
        return {"ok": False, "why": "Tell me how long it should be, from 10 minutes up."}
    elif s and kind == s["kind"] and s["origin"] == "runharness":
        new = c.reshape(s, minutes=minutes)
    else:
        new = plan.make(c.profile, c.limits, day, kind, minutes)
    same = s or next((x for x in c.s.sessions(day, day) if x["status"] in ("planned", "done") and (x["kind"] == "strength") == (kind == "strength") and x["kind"] != "rest"), None)
    if same and same["status"] == "done":
        return {"ok": False, "why": f"You already ran on {day_name(day)}. Pick another day."}
    if same and same["kind"] == "race":
        return {"ok": False, "why": f"{day_name(day)} is race day."}
    if same:
        new = {**new, "id": same["id"], "event_id": same.get("event_id"), "origin": same["origin"], "sync": same["sync"]}
    change, better = [{"date": day, "before": same, "after": new}], None
    if not sure and (bad := risks(c, change)[1]):
        near = [d for i in range(7) if (d := add_days(monday(day), i)) >= t and d != day and not any(x["kind"] in RUN_KINDS and x["status"] in ("planned", "done") for x in c.s.sessions(d, d))]
        if bad[0]["key"] == "beginner_run":
            row = next((w for w in c.s.get("season", []) if w["week"] == monday(day)), {})
            r, w, z = planner.STAGES[min(row.get("stage") or 0, 6)]
            better = (f"I'd run and walk, like the rest of your week: {r} times {w:g} min of running.", {"label": "Make it a run-walk", "kind": "runwalk", "reps": r, "work_min": w, "rest_min": z})
        elif bad[0]["key"] in ("stacked", "before_long") and not same and (d := next((d for d in sorted(near, key=lambda d: abs((D(d) - D(day)).days)) if not risks(c, [{"date": d, "before": None, "after": {**new, "date": d}}])[1]), None)):
            better = (f"I'd do it on {day_name(d)}, with an easy day on both sides.", {"label": f"Put it on {day_name(d)}", "date": d})
        elif kind in SOFT and (m := next((m for m in range(5 * int((new["minutes"] - 1) // 5), 15, -5) if not risks(c, [{**change[0], "after": c.reshape(new, minutes=m)}])[1]), None)):
            better = (f"I'd keep it to {m} minutes.", {"label": f"Make it {m} min", "minutes": m, "km": None})
        elif is_hard(new) and (m := next((m for m in range(min(5 * int(new["minutes"] // 5), 45), 15, -5) if not risks(c, [{**change[0], "after": plan.make(c.profile, c.limits, day, "easy", m)}])[1]), None)):
            better = (f"I'd keep this day easy, {m} minutes, and do the hard one another day.", {"label": "Make it easy instead", "kind": "easy", "minutes": m})
        elif not s:
            better = ("I'd leave it out, or take another run off this week to make room.", None)
    return own(c, change, f"{new['title']} on {day_name(day)}", sure, ask, better)


def prefs(c, b):
    """What the plan is built around: time on a normal day, what to avoid, terrain, strength days, experience."""
    p, new = c.profile, {}
    if "max_min" in b and (b["max_min"] is None or isinstance(b["max_min"], (int, float)) and 20 <= b["max_min"] <= 240):
        new["max_min"] = b["max_min"]
    if isinstance(b.get("avoid"), list):
        new["avoid"] = [k for k in REP_KINDS if k in b["avoid"]]
    if b.get("terrain") in ("", "flat", "treadmill", "trail"):
        new["terrain"] = b["terrain"]
    if isinstance(b.get("strength_days"), list):
        new["strength_days"] = [d for d in WD if d in b["strength_days"]]
    if b.get("level") in ("new", "regular", "experienced"):
        new["level"] = b["level"]
    new = {k: v for k, v in new.items() if v != p.get(k)}
    if not new:
        return {"ok": False, "why": "That's how it already is."}
    return replan(c, "You changed what the plan is built around.", title="Your plan, the way you like it", **new)


# ---------------------------------------------------------------- moving one session by hand
def move(c, sid, to, sure=False):
    """Drag or tap to another day. A full day swaps. A move that breaks a rule warns first and names a better day."""
    s = c.s.session(sid or "")
    if not s or s["status"] != "planned" or not re.fullmatch(r"\d{4}-\d\d-\d\d", to or "") or not c.today <= to <= add_days(c.today, 60) or s["kind"] == "race":
        return {"ok": False, "why": "The race stays where it is." if s and s["kind"] == "race" else "I can't move it there."}
    if s["date"] == to:
        return {"ok": True}
    there = next((x for x in c.s.sessions(to, to) if x["status"] in ("planned", "done") and x["kind"] in RUN_KINDS), None) if s["kind"] in RUN_KINDS else None
    if there and (there["status"] == "done" or there["kind"] == "race"):
        return {"ok": False, "why": f"{day_name(to)} already has {there['title']}."}

    def broken(day):
        x = next((y for y in c.s.sessions(day, day) if y["status"] in ("planned", "done") and y["kind"] in RUN_KINDS), None) if s["kind"] in RUN_KINDS else None
        moved = [{**s, "date": day}] + ([{**x, "date": s["date"]}] if x else [])
        if x and (x["status"] == "done" or x["kind"] == "race"):
            return "stop", "taken"
        if h := c.hold_blocks(moved):
            return "stop", h[0]["evidence"]
        if why := pain_first(c, moved):
            return "stop", why
        around = [y for y in c.s.sessions(add_days(min(day, s["date"]), -2), add_days(max(day, s["date"]), 2)) if y["status"] in ("planned", "done")]
        ids, seen = {m["id"] for m in moved}, {f["evidence"] for f in rules.structure_flags(around)}
        new = [f for f in rules.structure_flags([y for y in around if y["id"] not in ids] + moved) if f["evidence"] not in seen]
        if new:
            return "warn", f"{new[0]['title']}. {new[0]['evidence']}"
        if monday(day) != monday(s["date"]) and c.profile.get("goal"):
            wk = monday(day)
            row = [y for y in c.s.sessions(wk, add_days(wk, 6)) if y["status"] == "planned" and y["id"] not in ids] + [m for m in moved if monday(m["date"]) == wk]
            if f := next((f for f in c.check_week(wk, row) if f["level"] == "block"), None):
                return "warn", f"{f['title']}. {f['evidence']}"
        return None

    bad = broken(to)
    if bad and (bad[0] == "stop" or not sure):
        days = [add_days(monday(s["date"]), i) for i in range(7)]
        good = next((d for d in sorted(days, key=lambda d: (abs((D(d) - D(to)).days), d)) if d >= c.today and d not in (to, s["date"]) and not broken(d)), None)
        return {"ok": False, "warn": bad[1], "can_force": bad[0] == "warn", "better": good and {"date": good, "day": day_name(good)}}
    c.apply([{"date": s["date"], "before": s, "after": {**s, "date": to}}] + ([{"date": to, "before": there, "after": {**there, "date": s["date"]}}] if there else []), "moved by you")
    return {"ok": True, "text": f"{s['title']} is on {day_name(to)} now" + (f", and {there['title']} on {day_name(s['date'])}." if there else ".")}


# ---------------------------------------------------------------- once a week, and after a race
def roll(c):
    """The first look at a new week: race over, plan off track, or a rolling plan that needs its next weeks."""
    p, m = c.profile, monday(c.today)
    g = p.get("goal")
    race = p.get("race")
    if race and race["date"] < c.today and (not g or g["kind"] in ("race", "start")):
        return race_over(c, race)
    if not g or c.s.get("rolled") == m:
        return
    c.s.set("rolled", m)
    if (g.get("first") or g.get("since") or "") >= m:
        return
    season = c.s.get("season", [])
    last = next((w for w in season if w["week"] == add_days(m, -7)), None)
    ahead = [w for w in season if w["week"] >= m]
    if g["kind"] in ("recover", "comeback", "start") and not ahead:
        return
    ran = (c.weeks().get(add_days(m, -7)) or {}).get("km") or 0
    if g["kind"] == "recover":
        return
    lost = [s for s in c.s.sessions(add_days(m, -7), add_days(m, -1)) if s["kind"] in RUN_KINDS and s["status"] == "missed" and not s.get("settled")]
    off_track = last and last["km"] and not last.get("off") and (ran < .7 * last["km"] or ran > 1.15 * last["km"])
    seen_now = not p.get("based_on_data") and sum(w.get("km", 0) > 0 for w in c.weeks().values()) >= 2
    if off_track or len(ahead) < 4 and g["kind"] in ("general", "maintain") or seen_now:
        out = replan(c, "A new week, from what you really ran", ask=False)
        if seen_now:
            c.s.set("profile", {**c.s.get("profile", {}), "based_on_data": True})
        if out["ok"] and out["next"][0] and off_track and abs(out["next"][0]["km"] - out["next"][1]["km"]) >= 1:
            a, b = out["next"]
            c.say((f"Last week was {ran:g} km instead of {last['km']:.0f} km. " if ran < last["km"] else f"You ran {ran:g} km last week, more than the {last['km']:.0f} km we planned. ") + f"So this week is {b['km']:.0f} km, not {a['km']:.0f} km. " + ("I don't add missed km back." if ran < last["km"] else "Let it sink in first."), kind="note")
    for s in lost:
        c.s.put_session({**s, "settled": True})


def race_over(c, race):
    """The race is done: easy weeks first, on their own. What comes next is the runner's choice."""
    p = c.profile
    km, start = race.get("km") or 42.2, monday(race["date"])
    was = p.get("goal") or {"kind": "race", **race}
    goal = {"kind": "recover", "km": km, "date": race["date"], "since": add_days(start, 7), "after": was.get("name") or planner.race_name(km)}
    old = {k: v for k, v in c.weeks().items()}
    before = [old.get(add_days(start, -7 * i), {}).get("km") or 0 for i in range(1, 9)]
    usual = max([sum(before[i:i + 4]) / 4 for i in range(5)] + [6])
    first = add_days(start, 7)
    easy = p.get("easy_pace_secs") or planner.EASY_PACE[p["level"]]
    prof = {**p, "goal": goal, "race": None, "tune": None, "dials": {"volume": 0, "difficulty": 0}}
    b = {"km": usual, "minutes": round(usual * easy / 60), "longest_km": 12, "runs": 0, "usual_km": usual, "off_weeks": 0, "said_km": None, "source": "data", "since_down": 0,
         "history": {add_days(start, -7 * i): {"km": before[i - 1], "minutes": before[i - 1] * easy / 60, "hard_min": 0} for i in range(1, 9)}}
    r = planner.propose(prof, b, first, c.limits, options=False)
    if not r["ok"]:
        return
    install(c, r["profile"], r["weeks"], "The race is done")
    n = planner.AFTER[planner.race_class(km)][0]
    c.say(f"Your {race['name']} is behind you. Well done for getting there. Now {n} days with no running, then easy weeks. Muscles and joints need longer than you'd think, even when you feel fine. Feeling flat or a bit lost after a big day is normal too. After that, you choose what's next.", kind="note")


def whats_next(c):
    """Suggestions once the last weeks of a plan are here, or None."""
    g, season = c.profile.get("goal"), c.s.get("season", [])
    if not g or g["kind"] not in ("recover", "comeback", "start") or not season:
        return None
    last = season[-1]["week"]
    if c.today < (last if g["kind"] == "recover" else add_days(last, 5)):
        return None
    w = [x["km"] for x in c.weeks().values()][-8:]
    return {"title": "What's next?", "text": "Your easy weeks are nearly done." if g["kind"] == "recover" else "This plan ends here. You did the work.", "options": [{"label": x["label"], "goal": x["goal"]} for x in planner.next_goals({**c.profile, "goal": g}, max(w or [0]))][:4]}


def expected(c):
    """The range for race day, as it looks now."""
    p, race = c.profile, c.profile.get("race")
    if not race:
        return None
    km = race.get("km") or 42.2
    w = [x["km"] for k, x in c.weeks().items() if k < monday(c.today)][-6:]
    return planner.race_range(p, km, max(w or [p.get("start_km") or 0]), max(0, (D(race["date"]) - D(c.today)).days // 7))


# ---------------------------------------------------------------- one sentence, no brain needed
WISH = r"\b(?:make|set|want|wanna|plan|change|swap|replace|raise|increase|bump|lower|reduce|drop|cut|let['’]?s|like|do|run|add|put|target|aim|give me|go|turn|peak|build)\b"
KIND_WORDS = (("hm", r"\bhalf[- ]marathon (?:pace|effort)|\bhm pace"), ("mp", r"\bmarathon (?:pace|effort)|\bmp\b|\brace pace"), ("sub_t", r"\bthreshold|\bsub-?t\b|\blt2?\b"), ("tempo", r"\btempo"), ("hills", r"\bhills?\b"), ("fartlek", r"\bfartlek"),
              ("intervals", r"\bintervals?\b|\bvo2|\btrack\b|\brepeats?\b|\breps\b"), ("strides", r"\bstrides"), ("recovery", r"\brecovery"), ("long", r"\blong(?:er|est)? run\b"), ("easy", r"\beasy\b"), ("strength", r"\bstrength|\bgym\b"))


def day_in(t, today):
    """The day a sentence names, from today on, or None."""
    if re.search(r"\btoday\b|\btonight\b", t):
        return today
    if "tomorrow" in t:
        return add_days(today, 1)
    if not (m := re.search(r"\b(next )?(mon|tue|wed|thu|fri|sat|sun)(?:day|sday|nesday|rsday|urday)?(?:['’]?s)?\b", t)):
        return None
    ahead = (["mon", "tue", "wed", "thu", "fri", "sat", "sun"].index(m[2]) - D(today).weekday()) % 7
    return add_days(today, ahead + (7 if m[1] and add_days(today, ahead) <= add_days(monday(today), 6) else 0))


UNWELL = r"\bunwell\b|\bvomit\w*|\bthr(?:ow|ew|own|owing) up\b|\bswollen\b|\bach(?:e|es|ing|y)\b|\bthrobb\w+|\bdizz\w+|\bnot (?:feel|feeling) (?:well|good|great|right)\b|\bfeel(?:ing)? (?:\w+ )?(?:rubbish|terrible|awful|crap|bad|rough|ill|sick)\b" \
         r"|\bsprain\w*|\btwist\w*|\bpulled\b|\bstrain\w*|\bswell\w*|\bsoreness\b|\bcramp\w*|\blimp\w*|\bhobbl\w*|\binfection\b|\bcough\w*|\bnause\w*|\bdiarrh\w*|\btemperature\b|\bchills\b|\bheadache\w*|\bmigraine\w*|\billness\b"
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"


def unwell(t):
    """Pain, injury or illness anywhere in it. Matching too much is cheap: the sentence then goes on to the pain questions or the brain."""
    return reason_in(t) in ("pain", "sick") or bool(rules.find_part(t)[0] or feedback.niggle(t) or re.search(UNWELL, t) or re.search(BELOW, t))


def wished(c, t):
    """What the runner wants to change about a week, the whole build or one session, in their own words. None when it isn't that clear."""
    if t.rstrip().endswith("?") or not re.search(WISH, t) or re.search(r"\b(?:ran|did|was|were|have (?:run|done)|missed|skipped|hurts?|pain|not|can['’]?t|cannot|don['’]?t|won['’]?t|race)\b", t):
        return None
    if unwell(t) or reason_in(t) == "tired":  # health comes before a wish
        return None
    if re.search(r"\b(?:move|shift|swap|instead|from now on)\b|\bby \d|\d ?(?:km|k|miles?|mi|min\w*) (?:more|less|longer|shorter|to|from)\b", t) or re.search(r"\b\d{1,2}(?:st|nd|rd|th)? (?:of )?" + MONTH, t) \
            or len(set(re.findall(r"\b(mon|tue|wed|thu|fri|sat|sun)(?:day|sday|nesday|rsday|urday|s)?\b", t))) > 1:
        return None  # another day, a date or "5 km more": not a plain new number
    far = lambda n, u: round(float(n) * (1.609 if u and u.startswith("mi") and not u.startswith("min") or not u and c.profile["units"] == "mi" else 1), 1)
    reps = re.search(r"\b(\d{1,2}) ?(?:x|×|\*|times) ?(\d+(?:[.,]\d+)?) ?(km|k|miles?|mi|min\w*|m|sec\w*|s)\b", t)
    kms = re.search(r"\b(\d{1,3}(?:[.,]\d+)?) ?(km|k|kilomet\w+|miles?|mi)\b", t) if not reps else None
    mins = re.search(r"\b(\d{2,3}) ?min", t) if not reps else None
    km, day, kind = kms and far(kms[1].replace(",", "."), kms[2]), day_in(t, c.today), next((k for k, pat in KIND_WORDS if re.search(pat, t)), None)
    if km and not day and re.search(r"\blongest (?:run|long run)\b", t):
        return peak(c, long=km)
    if km and not day and kind != "long" and (m := re.search(r"\b(this|next) week\b", t)):
        return week_target(c, add_days(monday(c.today), 7 * (m[1] == "next")), km, ask=True)
    if km and not day and re.search(r"\bweekly\b|\b(?:a|per|each|every) week\b|\bmileage\b|\bvolume\b|\bpeak\b", t):
        return peak(c, km=km)
    if not (day or kind == "long" and (km or mins)) or not (reps or km or mins or kind):
        return None
    if day and kind == "long" and not km and not mins:
        return None
    if not day:  # "make the long run 25 km"
        s = next((x for x in c.coming(14) if x["kind"] == "long"), None)
        return edit(c, {"id": s["id"], "km": km, "minutes": mins and int(mins[1])}, ask=True) if s else None
    s = next((x for x in c.s.sessions(day, day) if x["status"] == "planned" and x["kind"] in RUN_KINDS), None)
    b = {"id": s["id"] if s and kind != "strength" else None, "date": day, "kind": kind}
    if reps:
        n, unit = float(reps[2].replace(",", ".")), reps[3]
        easy = c.profile.get("easy_pace_secs") or 390
        dist = n / 1000 if unit == "m" else far(n, unit) if unit in ("km", "k") or unit.startswith("mi") and not unit.startswith("min") else None
        work = dist * easy * .76 / 60 if dist else n / 60 if unit.startswith("s") else n
        work = max(.5, round(work * 2) / 2)
        b.update(kind=kind if kind in REP_KINDS else "intervals" if work <= 5.5 else "sub_t", reps=int(reps[1]), work_min=work, rest_min=2 if work > 1.5 else 1.5)
        return edit(c, b, ask=True)
    if kind in REP_KINDS:  # "hills on Thursday": a size that fits the week
        q = planner.sized(kind, max((c.weeks().get(add_days(monday(day), -7)) or {}).get("minutes") or 0, 150), planner.ready({**c.profile, "goal": c.profile.get("goal") or {"kind": "general"}}), .3)
        return edit(c, {**b, "reps": q[1], "work_min": q[2], "rest_min": q[3]}, ask=True) if q else None
    if km or mins:
        return edit(c, {**b, "kind": kind or (s["kind"] if s and s["kind"] in SOFT else "easy"), "km": km, "minutes": mins and int(mins[1])}, ask=True)
    return edit(c, {**b, "minutes": min(s["minutes"], 60) if s else 40}, ask=True)


def quick(c, text):
    """Everyday requests that code can read by itself. Returns True when it was handled."""
    t = text.lower()
    q = t.rstrip().endswith("?")
    if r := not c.s.get("pain_hold") and wished(c, t):
        if a := r.get("ask"):  # a peak that safe steps don't reach: the safe version to approve, and where to overrule it
            r = peak(c, a["km"], a["long"], safe=True)
            c.say(f"{a['why']} {a['risk']} {a['advice']} If you want yours anyway, go to Plan, Change my plan, Weekly distance.", kind="proposal" if r.get("proposal") else "note", **({"proposal": r["proposal"]} if r.get("proposal") else {}))
        else:
            c.say(r["why"] if not r["ok"] else "That carries a risk, so have a look before you decide." if r.get("risk") else "Here is what it changes.", kind="proposal" if r.get("proposal") else "note", **({"proposal": r["proposal"]} if r.get("proposal") else {}))
        return True
    if (m := re.search(r"\b(?:have|got|only|can i (?:do|run)|want to (?:do|run)) (?:only |about |just |for )?(\d{2,3}) ?min", t)) and not unwell(re.sub(r"\bsore legs\b|\blegs (?:are |feel )?(?:(?:still|just|a|bit|little|really|very|so|pretty|quite) )*sore\b|\bno pain\b|\bit['’]?s (?:\w+ )?cold\b|\bcold (?:outside|out|weather|today)\b", "", t)):  # sore legs get an easy one below
        state = "tired" if re.search(r"\btired\b|\bheavy\b|\bdead\b|\bsore\b|\bexhaust", t) else "fresh" if re.search(r"\bfresh\b|\bgood\b|\bgreat\b|\bfast\b", t) else "ok"
        workout_now(c, int(m[1]), state)
        return True
    g = c.profile.get("goal")
    if not g:
        return False
    if re.search(r"\bhow fast (?:will|can|could|would)\b|\bwhat time (?:will|can|could|should|would)\b|\b(?:predict|expected)\b.*\b(?:time|finish|race)\b", t) and (r := expected(c)):
        c.say(f"Right now I'd expect {r['text']}. That's based on {r['basis']}, so take it as {r['sure']}. It gets sharper as you train.", kind="answer")
        return True
    if q:
        return False
    if (why := reason_in(t)) == "pain" and len(t.split()) <= 12 and not re.search(r"\bno pain\b|\bno longer\b|\bgone\b|\bbetter\b|\bmiss", t) and not c.s.get("pain_hold"):
        c.set_flow({"kind": "pain", "said": text})
        c.say("Sorry to hear that. Is it sharp, getting worse as you run, or changing your stride? Tell me where it is, too.", kind="ask")
        return True
    if re.search(r"\bnot (?:feeling|feel)\b.*(?:100|well|great|good|right)|\bunwell\b|\bfeel(?:ing)? (?:like |a bit |really |pretty )*(?:rubbish|terrible|awful|crap|bad|rough|off|ill|sick|tired|exhausted)\b", t) and "miss" not in t and len(t.split()) <= 12:
        if why in ("tired", "sick") and c.next_session():
            c.on_unwell(text, {})
        else:
            c.start_unwell()
        return True
    if re.search(r"\b(?:train(?:ing)? for|switch to|new goal|change (?:my |the )?goal|instead)\b", t):
        from .start import read
        new, _ = read(text, c.today)
        if new.get("kind") and (new["kind"], new.get("km")) != (g["kind"], g.get("km")):
            c.say("That's a new goal. Let's set it up properly, so you can see the plan before anything changes. Your history stays.", kind="answer", start=text[:300])
            return True
    if g["kind"] == "race" and re.search(r"\brace\b|\brun\b|\bparkrun\b", t):
        from .start import date_in, distance_in
        day, km = date_in(t, c.today)[0], distance_in(t)
        if day and re.search(r"\b(?:move|moved|change|changed|shift|postponed|now on|is on)\b", t) and "race" in t and (not km or km == g["km"]):
            say_replan(c, race_date(c, day), "", "Here is the plan to your new race day.")
            return True
        if day and km and km < g["km"] and day < g["date"]:
            say_replan(c, tuneup(c, km, day), "", "A smaller race on the way is a good idea. Here is what it changes.")
            return True
    if re.search(AWAY_WORDS, t) and (w := window(t, c.today)):
        mode = "none" if re.search(r"\bno running\b|\bcan['’]?t run\b|\bwithout running\b", t) else "easy" if re.search(r"\beasy\b|\ba little\b|\bless\b", t) else None
        if not mode:
            c.set_flow({"kind": "away", "from": w[0], "to": w[1]})
            c.say(f"{span(*w)}. How should I plan those days?", kind="ask", chips=["No running", "Easy only", "Normal"])
        else:
            say_replan(c, away(c, w[0], w[1], mode), "", "Here is how the weeks around it would look.")
        return True
    if re.search(r"\b(?:can only|only|now|from now on|change|switch)\b.*\brun(?:ning)?\b|\brunning days\b", t):
        from .start import days_in
        if len(days := days_in(t)) >= 2:
            say_replan(c, days_changed(c, days), "", "Here is the plan on your new days.")
            return True
    if re.search(r"\b(?:can|could|want to|only|like to) (?:only )?run (?:\d|two|three|four|five|six|seven) (?:days?|times)\b|\b(?:\d|two|three|four|five|six|seven) (?:running )?days (?:a|per) week\b", t):
        c.set_flow({"kind": "days"})
        c.say(f"Good to know. Which days? Right now it's {', '.join(c.profile['days'])}.", kind="ask")
        return True
    if re.search(r"\btoo (?:hard|much|easy)\b", t) and len(t.split()) <= 9:
        feel(c, "easy" if "too easy" in t else "hard")
        return True
    return False


def race_date(c, day):
    g = c.profile.get("goal")
    if not g or g["kind"] not in ("race", "start"):
        return {"ok": False, "why": "This plan has no race day."}
    if not add_days(c.today, 7) <= day <= add_days(c.today, 550):
        return {"ok": False, "why": "Pick a day at least a week from now."}
    return replan(c, "Your race day changed.", title=f"Race day on {planner.long_name(day)}", goal={**g, "date": day, "tuneups": [t for t in g.get("tuneups") or [] if t["date"] < add_days(day, -9)]})


def days_changed(c, days, long_day=None):
    days = [d for d in WD if d in days]
    if len(days) < 2:
        return {"ok": False, "why": "Pick at least two days."}
    old = c.profile["long_day"]
    long_day = long_day if long_day in days else old if old in days else next((d for d in ("Sun", "Sat") if d in days), days[-1])
    return replan(c, f"You run on {', '.join(days)} from next week, with the long run on {long_day}.", title="Your new running days", days=days, long_day=long_day)
