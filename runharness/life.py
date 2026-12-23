"""What happens to a goal plan when real life happens: missed runs, holidays, new days, a new goal, race day.

Every change is a rebuild from today, from what was really run. The same builder and the same judge as for a new plan, so a
change can never sneak past a limit. Lost km are never added back.
"""
import re

from . import calc, plan, planner, rules
from .calc import D, add_days, hm, monday
from .plan import WD, day_name
from .store import new_id
from .workout import RUN_KINDS, is_hard

SEASON = ("week", "phase", "km", "minutes", "long_km", "long_min", "down", "race", "left", "usual", "stage", "off")
AWAY = {"none": "no running", "easy": "easy running only", "normal": "running as normal"}


def first_monday(c):
    """A plan starts this week on a Monday or Tuesday when nothing was run yet, otherwise next Monday."""
    m = monday(c.today)
    return m if D(c.today).weekday() <= 1 and not (c.weeks().get(m) or {}).get("km") else add_days(m, 7)


def base(c, start, p, said=None):
    """The baseline, counting the current week as it will probably end."""
    done, m = c.weeks(), monday(c.today)
    if start > m and (now := c.history(include_planned=True).get(m)):
        done = {**done, m: {**(done.get(m) or {}), **now, "longest_km": max((done.get(m) or {}).get("longest_km") or 0, max([s["km"] for s in c.s.sessions(c.today, add_days(m, 6)) if s["status"] == "planned" and s["kind"] in RUN_KINDS and s["kind"] != "race"] or [0]))}}
    return planner.baseline(done, c.today, start, p.get("easy_pace_secs") or planner.EASY_PACE[p["level"]], said, mid=bool(c.s.get("season") and c.profile.get("goal")))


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
    b = base(c, start, p, said=c.profile.get("start_km"))
    if b["source"] != "data" and season:  # no data at all: go by the plan as it stands
        row = next((w for w in reversed(season) if w["week"] < start and w["km"] and not w["down"]), None)
        if row:
            b.update(km=row["km"], minutes=row["minutes"], longest_km=max(w["long_km"] for w in season if w["week"] < start), usual_km=row["km"], history={w["week"]: {"km": w["km"], "minutes": w["minutes"], "hard_min": 0} for w in season if w["week"] < start})
    past = [w["down"] for w in season if w["week"] < start]
    since = next((i for i, down in enumerate(reversed(past)) if down), len(past))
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
            c.say(f"I planned again from today, starting from what you really ran. {when} is {b['km']:.0f} km instead of {a['km']:.0f}. The missed km stay missed: catching up is how people get hurt.", kind="note")
    elif not out["ok"]:
        say_replan(c, out, "", "")


# ---------------------------------------------------------------- holidays, busy weeks, days, races, single workouts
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
    if g.get("since") and g["since"] >= m:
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
            c.say((f"Last week was {ran:g} km instead of {last['km']:.0f}. " if ran < last["km"] else f"You ran {ran:g} km last week, more than the {last['km']:.0f} we planned. ") + f"So this week is {b['km']:.0f} km, not {a['km']:.0f}. " + ("I don't add missed km back." if ran < last["km"] else "Let it sink in first."), kind="note")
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
    c.say(f"Your {race['name']} is behind you. Well done for getting there. Now {n} days with no running, then easy weeks. Muscles and joints need longer than you'd think, even when you feel fine. After that, you choose what's next.", kind="note")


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
def quick(c, text):
    """Everyday requests that code can read by itself. Returns True when it was handled."""
    t = text.lower()
    q = t.rstrip().endswith("?")
    if m := re.search(r"\b(?:have|got|only|can i (?:do|run)|want to (?:do|run)) (?:only |about |just |for )?(\d{2,3}) ?min", t):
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
    if re.search(r"\bholiday|\bvacation|\btravel|\baway\b|\bbusy\b|\bno time\b|\bcan['’]?t run\b", t) and (w := window(t, c.today)):
        mode = "none" if re.search(r"\bno running\b|\bcan['’]?t run\b|\bwithout running\b", t) else "easy" if re.search(r"\beasy\b|\ba little\b|\bless\b", t) else None
        if not mode:
            c.set_flow({"kind": "away", "from": w[0], "to": w[1]})
            c.say(f"{D(w[0]).day} {D(w[0]):%B} to {D(w[1]).day} {D(w[1]):%B}. How should I plan those days?", kind="ask", chips=["No running", "Easy only", "Normal"])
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
