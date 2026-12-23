"""Demo data for a fictional runner, a stand-in Intervals.icu, and a scripted brain. No real person's data is in here."""
import json
import random
from datetime import date

from . import calc, feedback, plan, prompts, rules, workout
from .calc import add_days, monday
from .intervals import FakeServer

LTHR = 172
PROFILE = {"name": "Demo", "lthr": LTHR, "max_hr": 189, "threshold_pace_secs": 292, "easy_pace_secs": 378, "thresholds_from": "30-min time trial (demo)",
           "goals": {"A": "3:45", "B": "3:55", "C": "4:10"}, "history": "Two half marathons, first marathon.", "injuries": "Left calf strain two years ago.",
           "climate": "Cool winters, humid summers.", "devices": "GPS watch, wrist heart rate.", "why": "To see what I can do", "block": "Not enough time", "onboarded": True}
# The demo week is anchored on today, so there is always a hard session just finished: offset -> (kind, minutes, reps, work, rest)
WEEK = {0: ("sub_t", 0, 3, 10, 2), 2: ("easy", 45), 4: ("long", 95), 6: ("easy", 40)}


def _run_streams(s, rng, off_hr=0, faster=0.0):
    """Second-by-second heart rate and speed for a planned session, with the lag a wrist sensor shows."""
    t, hr, v, laps, h, clock = [], [], [], [], 105.0, 0
    leaves = workout.flat(s["steps"])
    work = [x["lo"] >= 91 for x in leaves]
    n = 0
    for leaf, is_work in zip(leaves, work):
        n += is_work
        pct = (leaf["lo"] + leaf["hi"]) / 2 + (0 if is_work else 1)
        goal = pct * LTHR / 100 + off_hr + (n * 1.6 - 3.5 if is_work else 0)
        speed = 1000 / (plan.pace_at(pct, PROFILE) * (1 - faster - (0.008 * n if is_work else 0)))
        start = len(hr)
        for _ in range(leaf["secs"]):
            h += (goal - h) / (28 if goal > h else 40)
            t.append(clock), hr.append(round(h + rng.gauss(0, 0.8))), v.append(round(speed + rng.gauss(0, 0.05), 2))
            clock += 1
        d = sum(v[start:])
        settled = hr[start + min(90, leaf["secs"] // 3):]
        laps.append({"type": "WORK" if is_work else "RECOVERY", "label": f"Rep {n}" if is_work else None, "moving_time": leaf["secs"], "distance": d,
                     "average_speed": d / leaf["secs"], "average_heartrate": round(sum(settled) / len(settled)), "max_heartrate": max(hr[start:])})
    return t, hr, v, laps


def server(today, days=56):
    """A stand-in calendar with eight weeks of history, one run finished this morning, and the next week planned."""
    rng, lim = random.Random(7), rules.DEFAULTS
    acts, details, well, events = [], {}, [], []
    ctl, atl, past = 30.0, 30.0, []
    for off in range(-days, 1):
        day = add_days(today, off)
        weeks_ago = (date.fromisoformat(monday(today)) - date.fromisoformat(monday(day))).days // 7
        scale = {8: 0.72, 7: 0.76, 6: 0.8, 5: 0.84, 4: 0.64, 3: 0.88, 2: 0.93, 1: 0.97}.get(weeks_ago, 1.0)
        load, shape = 0, WEEK.get(off % 7)
        if shape:
            kind, mins, *w = shape
            if kind == "sub_t":
                w = (3, 8, 2) if weeks_ago > 4 else (4, 6, 2) if weeks_ago == 4 else (3, 9, 2) if weeks_ago > 1 else (3, 10, 2)
            s = plan.make(PROFILE, lim, day, kind, round(mins * scale), *w)
            hot = 4 if weeks_ago in (5, 6) else 0
            t, hr, v, laps = _run_streams(s, rng, off_hr=hot, faster=0.004 * (8 - weeks_ago) - (0.02 if hot else 0))
            km, aid = sum(v) / 1000, f"d{off + days}"
            load = round(sum((h / LTHR) ** 2 for h in hr) / 3600 * 100)
            acts.append({"id": aid, "type": "Run", "start_date_local": f"{day}T07:{rng.randrange(5, 40):02d}:00", "name": s["title"], "distance": km * 1000, "moving_time": len(hr),
                         "average_heartrate": round(sum(hr) / len(hr)), "max_heartrate": max(hr), "icu_training_load": load, "total_elevation_gain": round(km * rng.uniform(3, 9)),
                         "average_cadence": rng.choice((84, 85, 86)), "decoupling": round(rng.uniform(0.4, 3.8), 1), "source": "GARMIN_CONNECT", "device_name": "Demo watch"})
            details[aid] = {"laps": laps, "streams": [{"type": "time", "data": t}, {"type": "heartrate", "data": hr}, {"type": "velocity_smooth", "data": v}]}
        ctl, atl = ctl + (load - ctl) / 42, atl + (load - atl) / 7
        well.append({"id": day, "hrv": round(52 + rng.gauss(0, 3) + (1 if off > -4 else 0)), "restingHR": round(51 + rng.gauss(0, 0.9)), "sleepSecs": round(rng.gauss(7.3, 0.5) * 3600),
                     "sleepScore": rng.randrange(74, 94), "ctl": ctl, "atl": atl, "rampRate": ctl - past[-7] if len(past) >= 7 else 0})
        past.append(ctl)
    srv = FakeServer(acts, well, events, details, {"lthr": LTHR, "max_hr": 189, "threshold_pace": 1000 / 292})
    return srv


SAID = {"sub_t": ("RPE 7, one more rep in the tank, legs fine, no pain, slept ok, one gel before", 7), "easy": ("RPE 4, legs fine, no pain, slept well", 4),
        "long": ("RPE 5, legs a bit heavy at the end, no pain, slept well, two gels and water", 5)}


def fill(coach):
    """Give the demo runner a past: linked sessions, feedback, debriefs, a season and next week's plan."""
    s, t = coach.s, coach.today
    race = add_days(monday(add_days(t, 77)), 6)
    wd = lambda off: plan.WD[date.fromisoformat(add_days(t, off)).weekday()]
    days, long = [wd(o) for o in WEEK], next(o for o, x in WEEK.items() if x[0] == "long")
    s.set("profile", {**PROFILE, "days": days, "long_day": wd(long), "strength_days": [wd(long + 1)], "race": {"name": "Riverside Marathon (demo)", "date": race, "km": 42.2}})
    s.set("calendar_ok", True)
    s.set("checked", t)
    for off in range(-56, 8):
        if shape := WEEK.get(off % 7):
            kind, mins, *w = shape
            day = add_days(t, off)
            weeks_ago = (date.fromisoformat(monday(t)) - date.fromisoformat(monday(day))).days // 7
            if kind == "sub_t":
                w = (3, 8, 2) if weeks_ago > 4 else (4, 6, 2) if weeks_ago == 4 else (3, 9, 2) if weeks_ago > 1 else (3, 10, 2)
            s.put_session(coach.make(day, kind, mins, *w))
    s.set("season", plan.season(add_days(t, -56), race, 26, coach.limits, long_km=10))
    coach.push()
    coach.sync()
    runs = s.runs()
    for r in runs[:-1]:
        sess = s.session(r["session_id"]) if r.get("session_id") else None
        if not sess:
            plan_day = next((x for x in s.sessions(r["start"][:10], r["start"][:10])), None)
            if plan_day:
                r["session_id"] = plan_day["id"]
                s.put_run(r)
                sess = s.put_session({**plan_day, "status": "done", "run_id": r["id"]})
        words, rpe = SAID[sess["kind"]] if sess else SAID["easy"]
        fb = {"words": [words]}
        feedback.merge(fb, feedback.quick(words)[0])
        s.put_feedback(r["id"], {**fb, "rpe": rpe, "pain_free": True})
        if r["start"][:10] >= add_days(t, -14):
            f = {"kind": "after_run", "run_id": r["id"], "flags": rules.run_flags(r, sess, fb, coach.profile, coach.limits), "decided": True, "decision": {"text": "", "proposal": None, "protect": False}}
            coach.finish(f)
            d = s.debrief(r["id"])
            d.update(next="", next_session=None)
            s.put_debrief(r["id"], "Demo brain (scripted)", {k: v for k, v in d.items() if k not in ("brain", "created")})
    s.q("delete from messages")
    s.set("flow", None)
    s.add_doc("Notes on easy running (demo)", "Easy running builds the aerobic base. Most weekly running time should feel easy, at a pace where you can speak in full sentences.\n\n"
              "Strides are short, relaxed accelerations of about 20 seconds. Two sets of four in a week keep the legs quick without adding fatigue.\n\n"
              "Before a long run, eat a normal carbohydrate meal two to three hours ahead. During runs over 90 minutes, practise taking 30 to 60 grams of carbohydrate per hour.", author="RunHarness demo")


class ScriptedBrain:
    """Answers from the facts with fixed sentences. `say` overrides an answer by task; `fail` raises instead."""
    name, label = "demo", "Demo brain (scripted)"

    def __init__(self, say=None, fail=None):
        self.over, self.fail, self.calls = say or {}, fail, []

    def ask(self, system, prompt, schema):
        task = next(k for k, v in {"extract": feedback.SCHEMA, "debrief": prompts.DEBRIEF, "chat": prompts.CHAT, "review": prompts.REVIEW, "phase": prompts.PHASE, "race": prompts.RACE, "goal": prompts.GOAL, "plan": prompts.PLAN}.items() if v == schema)
        self.calls.append(task)
        if self.fail:
            raise self.fail
        facts = json.loads(prompt.split("<facts>\n", 1)[1].split("\n</facts>", 1)[0])
        out = getattr(self, "_" + task)(facts)
        return {**out, **self.over.get(task, {})} if isinstance(self.over.get(task, {}), dict) else self.over[task]

    def _extract(self, f):
        text = f["note"]
        got, _ = feedback.quick(text)
        n = got.get("niggles") or []
        q = lambda k: got.get(k) or next((c for c in feedback.clauses(text) if feedback.TOPIC[k].search(c)), None)
        return {"rpe": got.get("rpe"), "rpe_quote": got.get("rpe_words"), "legs_quote": q("legs"), "energy_quote": q("energy"), "fueling_quote": q("fueling"),
                "pain": "some" if n else "none" if got.get("pain_free") else "not_mentioned",
                "niggles": [{"part": x["part"] or "other", "side": x["side"] or "unknown", "kind": x["kind"], "quote": x["words"], **{k: x[k] for k in ("same_spot", "mild", *rules.URGENT)}} for x in n],
                "signs": [{"sign": s, "days": d, "quote": text} for s, d in rules.find_signs(text)], "red_flag_quote": None}

    none = {"action": "none", "session_id": None, "to_date": None, "minutes": None, "why": None}
    asked = {**none, **dict.fromkeys(("kind", "km", "reps", "work_min", "rest_min"))}

    def _debrief(self, f):
        a, p, c = f["actual"], f["planned"] or {}, f["plan_vs_actual"]
        warn = [x for x in f["flags"] if x["level"] in ("act", "warn")]
        reps = a["reps"]
        hard = bool(reps)
        head = "Good to stop and look at this." if any(x["level"] == "act" for x in warn) else "Controlled, and that was the point." if hard and not warn else "Easy, and done right." if not warn else "Good work, with one thing to watch."
        ev = (f"Reps were {' / '.join(r['pace'] for r in reps)} per km at HR {' / '.join(str(r['hr']) for r in reps)}, {c.get('hr_cap', 'with no cap set')}." if hard else
              f"You ran {a['minutes']} minutes" + (f" of {p['minutes']:g} planned" if p.get("minutes") else "") + (f" at HR {a['avg_hr']}." if a["avg_hr"] else ", and heart rate is missing."))
        if f["runner"]["rpe"]:
            ev += f" You called it RPE {f['runner']['rpe']:g}."
        if c.get("against_last_time"):
            ev += f" That's {c['against_last_time'].split(', compared')[0]} than last time." if "same" not in c["against_last_time"] else ""
        mean = ("One session doesn't prove fitness, but the direction is right." if hard else "This is the running that makes the hard days work.") + (" There is not enough data for a recovery score, so I go by how you feel." if f["recovery"]["score"] is None else "")
        n = f["next_session"]
        nxt = f"{n['weekday']} is {n['title'].lower() if n['kind'] == 'Easy' else n['title']}" + (f", HR {n['hr_cap']} or lower." if n.get("hr_cap") else ".") if n else "There's nothing planned yet."
        return {"headline": head, "evidence": ev, "meaning": mean, "flag_note": f"{warn[0]['title']}. {warn[0]['evidence']}" if warn else None, "next": nxt, "today_note": (f"{warn[0]['title']}. Let's keep an eye on it." if warn else "Good, controlled work. Now let it sink in." if hard else "Easy running, done the right way."), "change": dict(self.none)}

    def _chat(self, f):
        m = f["message"].lower()
        out = {"intent": "answer", "reply": "", "change": dict(self.asked), "reason": "none", "citations": [], "covered": "not_a_question"}
        s = (f["coming_sessions"] or [None])[0]
        day = next((x for x in f["coming_sessions"] if x["weekday"].lower() in m), s)
        why = next((r for r, w in {"sick_below_neck": ("fever", "stomach", "flu"), "sick_above_neck": ("cold", "sick", "nose"), "tired": ("tired", "exhausted"), "pain": ("pain", "hurt"), "heat": ("hot", "heat"),
                                   "life": ("work", "busy", "life", "travel")}.items() if any(x in m for x in w)), "none")
        if any(w in m for w in ("finished my run", "just ran", "rpe")):
            return {**out, "intent": "after_run", "reply": "Let's look at it."}
        if "miss" in m or "skip" in m or "can't run" in m:
            last = (f["recent_sessions"] or [None])[-1] if "missed" in m else None
            t = last or day
            return {**out, "intent": "missed", "reason": why, "reply": "That happens.", "change": {**self.asked, "action": "rest" if t else "none", "session_id": t and t["session_id"]}}
        if "move" in m and s:
            to = next((add_days(f["today"], i) for i in range(1, 9) if m.rstrip(".!?").endswith(plan.day_name(add_days(f["today"], i)).lower())), None)
            return {**out, "intent": "change", "reply": "That works for me.", "change": {**self.asked, "action": "move", "session_id": day["session_id"], "to_date": to}}
        if "?" in m and f["sources"]:
            x = f["sources"][0]
            return {**out, "covered": "yes", "reply": "Here is what your source says about it.", "citations": [{"source": x["title"], "quote": x["excerpt"].split(". ")[0]}]}
        if "?" in m:
            return {**out, "covered": "no", "reply": "Your sources don't cover that, so I'd rather not guess. Add one in Settings and ask me again."}
        return {**out, "reply": "Noted. I'll keep it in mind for the week."}

    def _review(self, f):
        w, up = [x for x in f["weeks"] if x["finished"]], [x for x in f["flags"] if x["level"] in ("act", "warn")]
        verdict = "Needs adjustment" if up else "On track"
        ev = f"You ran {' / '.join(format(x['km'], 'g') for x in w[-4:])} km over the last {len(w[-4:])} full weeks." + (f" {f['easy_share_3_weeks_pct']}% of your time was easy." if f["easy_share_3_weeks_pct"] else "")
        return {"verdict": verdict, "headline": up[0]["title"] + "." if up else "Steady weeks, and you're absorbing them.", "evidence": ev,
                "meaning": "The build is steady. The goal needs more weeks like these before I'd call it likely.", "next_week": "Same shape as before, with one small step." if not f["next_week"]["down_week"] else "A down week, so the work can sink in.",
                "sessions": [{"date": d["date"], "kind": d["kind"], "minutes": d["minutes"], "reps": d["reps"], "work_min": d["work_min"], "rest_min": d["rest_min"], "note": ""} for d in f["draft_week"]]}

    def _goal(self, f):
        return {"kind": "unclear", "focus": "none", "race_km": None, "dislikes": []}

    def _plan(self, f):
        first = "Start slower than you think, every single time." if f["runner"]["level"] == "starting" else "Keep the easy days truly easy, and the rest will follow."
        return {"note": f"This is built around your own days and what you do now. {first}", "weekly_km": [], "hard_days": [], "use": []}

    def _phase(self, f):
        return {"headline": "A steady block with few surprises.", "worked": "You kept the easy days easy and finished the hard ones under control.", "didnt": "Nothing broke, but the long run still has room to grow.",
                "niggles": "No pain pattern to report." if not f["niggles"] else "A few niggles came up, so we keep watching them.", "goal": "The goals stay as they are. The next long blocks will tell us more.", "next_phase": "The long run becomes the key session."}

    def _race(self, f):
        a = f["splits"].get((f["goal_check"]["goal_supported"] or "B")[0]) or next(iter(f["splits"].values()), {})
        return {"headline": "Start patient, finish strong.", "pacing": f"Settle at {a.get('pace_per_km', 'your goal pace')} per km and hold it.", "heart_rate": f"Stay under HR {f['hr_cap_first_half']} in the first half.", "fueling": "Your fueling still needs testing on long runs.",
                "kit": "Wear what you've already used on a long run.", "morning": "Eat what you ate before your best long run.", "rough_patch": "When it gets hard, think only about the next kilometre.", "unknowns": "The course profile and the weather are missing."}
