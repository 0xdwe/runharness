"""The coach's flows. Code decides and saves; a brain reads messy text and writes the note.

Order in every flow: save the runner's words, check red flags, then maybe call a brain, then validate, then save the rest.
"""
import re
import threading
from datetime import date, datetime

from . import calc, feedback, life, plan, planner, prompts, rules, workout
from .brain import BrainError, ask
from .calc import D, add_days, bpm, hm, monday, pace
from .intervals import PREFIX, HubError
from .plan import day_name
from .workout import HARD_KINDS, KINDS, RUN_KINDS, is_hard

QUESTIONS = {
    "rpe": ("How hard was it overall, from 1 to 10?", "rpe", []),
    "legs": ("How did your legs and body feel?", "chips", ["Legs fresh", "Legs fine", "Legs heavy"]),
    "pain": ("Any pain or niggles?", "chips", ["No pain"]),
    "pain_where": ("Where exactly does it hurt?", "chips", []),
    "pain_same": ("Is that the same spot as before?", "chips", ["Same spot", "New spot"]),
    "pain_kind": ("Was it sharp, did it get worse as you ran, or did it change your stride?", "chips",
                  ["None of these", "It was sharp", "It got worse", "It changed my stride"]),
    "energy": ("How were your sleep and energy?", "chips", ["Slept well, good energy", "Slept ok", "Slept badly, tired"]),
    "fueling": ("What did you eat and drink before and during the run?", "chips", ["Nothing"]),
    "lessons": ("You raced! What went well, and what would you do differently next time?", "chips", ["Skip"]),
}
PUSH = (r"\b(?:keep (?:on )?training|train through|(?:run|push|work) through (?:it|the|this|your)|push (?:on|hard|harder)|go (?:all[- ]out|hard)|"
        r"hammer|ignore (?:it|the|this|that)|no need to (?:rest|stop|worry)|skip the rest|stay on plan|as planned|nothing to worry)\b")
TOKEN = re.compile(r"\d+(?::\d\d)+|\d+(?:\.\d+)?")


def numbers_in(value, out=None):
    """Every number that appears anywhere in the facts, in the forms a coach would write it."""
    out = set() if out is None else out
    if isinstance(value, dict):
        for k, v in value.items():
            numbers_in(k, out), numbers_in(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            numbers_in(v, out)
    elif isinstance(value, bool) or value is None:
        pass
    elif isinstance(value, (int, float)):
        out |= {f"{abs(value):g}", f"{abs(value):.1f}", f"{abs(value):.0f}"}
    else:
        for t in TOKEN.findall(str(value)):
            out |= {t, t.lstrip("0") or "0"} | ({f"{float(t):g}"} if ":" not in t else set())
    return out


def ungrounded(texts, facts):
    ok = numbers_in(facts) | {"0", "1", "2", "3"}
    return [t for text in texts if text for t in TOKEN.findall(text) if t not in ok and (":" in t or f"{float(t):g}" not in ok)]


class Coach:
    def __init__(self, store, hub=None, coros=None, brain=None, today=None):
        self.s, self._hub, self._coros, self._brain = store, hub, coros, brain
        self._today = today or (lambda: date.today().isoformat())
        self.busy, self.lock, self.defer = None, threading.RLock(), False  # defer: the debrief will come in over MCP

    # ---------------------------------------------------------------- basics
    @property
    def today(self):
        return self._today()

    @property
    def profile(self):
        return {**plan.PROFILE, **self.s.get("profile", {})}

    @property
    def limits(self):
        return {**rules.DEFAULTS, **self.s.get("limits", {})}

    @property
    def flow(self):
        return self.s.get("flow")

    def set_flow(self, f):
        self.s.set("flow", f)

    def hub(self):
        return self._hub() if self._hub else None

    def brain(self):
        b = self._brain() if self._brain else None
        if not b:
            raise BrainError("none")
        return b

    def say(self, text, **meta):
        return self.s.say("coach", text, **meta)

    def think(self, status, schema, task, facts, check=None, system=prompts.COACH):
        self.busy = status
        return ask(self.brain(), system, prompts.prompt(task, facts), schema, check)

    def make(self, *a, **k):
        return plan.make(self.profile, self.limits, *a, **k)

    def reshape(self, s, **k):
        return plan.reshape(s, self.profile, self.limits, **k)

    # ---------------------------------------------------------------- data in
    def sync(self):
        """Pull from every connected source. One being down never stops the others."""
        self.busy = "Looking for new runs"
        status = self.s.get("sync", {})
        for name, fn in (("intervals", self._sync_hub if self.hub() else None), ("coros", self._sync_coros if self._coros and self._coros() else None)):
            if not fn:
                status.pop(name, None)
                continue
            try:
                note = fn()
                status[name] = {"ok": True, "at": datetime.now().isoformat(timespec="minutes"), "note": note}
            except Exception as e:
                known = isinstance(e, HubError)
                status[name] = {**status.get(name, {}), "ok": False, "error": str(e) if known else f"{name} sent something I couldn't read ({type(e).__name__})"}
        self.s.set("sync", status)
        self.link_runs()
        self.learn_paces()
        return status

    def _sync_hub(self):
        hub, t, p = self.hub(), self.today, self.profile
        if not p["onboarded"] and p["thresholds_from"] in ("estimated", "Intervals.icu") and (z := hub.thresholds()).get("lthr"):  # the runner's own zones count from the first run, not from the first plan
            self.s.set("profile", {**self.s.get("profile", {}), "lthr": z["lthr"], "max_hr": z.get("max_hr") or round(z["lthr"] / .9), "thresholds_from": "Intervals.icu"})
        since = add_days(t, -10 if self.s.runs() else -70)
        runs, stubs = hub.runs(since, t)
        for r in runs:
            run, state = self.s.add_run({k: v for k, v in r.items() if k != "ext"}, "intervals", r["ext"])
            if not run.get("detail") and run["start"][:10] >= add_days(t, -45):
                self.s.put_run({**run, **{k: v for k, v in hub.detail(r["ext"]).items() if v}, "detail": True})
        for r in self.s.runs():  # Intervals.icu leaves drift out for many runs, so it is worked out here
            if r.get("decoupling") is None and r.get("series") and (r.get("secs") or 0) >= 2400 and (d := calc.halves_drift(r["series"])) is not None:
                self.s.put_run({**r, "decoupling": d})
        for day, fields in hub.wellness(add_days(t, -70 if not self.s.wellness() else -10), t):
            self.s.add_wellness(day, fields, "intervals")
        self._sync_events(hub.events(monday(t), add_days(t, 28)), monday(t), add_days(t, 28))
        return f"{stubs} runs came from Strava, which doesn't let Intervals.icu share them" if stubs else ""

    def _sync_events(self, events, first, last):
        seen = set()
        for e in events:
            cat, ext, day = str(e.get("category") or ""), str(e.get("external_id") or ""), e["start_date_local"][:10]
            if ext.startswith(PREFIX):
                s = self.s.session(ext.removeprefix(PREFIX))
                if s:
                    seen.add(s["id"])
                    if s["sync"] == "written" and s["date"] != day:  # moved by hand on the calendar: the runner decides
                        s["date"] = day
                    self.s.put_session({**s, "event_id": e["id"], "sync": "written" if s["sync"] == "written" else s["sync"]})
            elif cat == "WORKOUT" and e.get("type") in ("Run", "TrailRun", "VirtualRun", "WeightTraining") or cat.startswith("RACE"):
                s = plan.from_event(e, self.profile, self.limits)
                old = self.s.session(s["id"]) or {}
                seen.add(s["id"])
                if not old and self.profile.get("goal") and s["kind"] in RUN_KINDS and s["kind"] != "race" and any(x["origin"] == "runharness" and x["status"] == "planned" and x["kind"] in RUN_KINDS for x in self.s.sessions(day, day)):
                    s = {**s, "status": "dropped", "why": "your RunHarness plan covers this day"}  # another app's plan on the same day would count twice
                self.s.put_session({**s, **{k: old[k] for k in ("status", "run_id") if old.get(k)}})
        for s in self.s.sessions(first, last):
            if s["id"] not in seen and s["sync"] == "written" and s["status"] == "planned":
                self.s.put_session({**s, "status": "dropped", "why": "removed on the calendar"})

    def _sync_coros(self):
        for day, fields in self._coros().recovery(add_days(self.today, -9), self.today):
            self.s.add_wellness(day, fields, "coros")
        return ""

    def link_runs(self):
        """Tie each run to the session it was, by calendar pairing first and by day second."""
        for r in self.s.runs(add_days(self.today, -21)):
            if r.get("session_id"):
                continue
            free = [s for s in self.s.sessions(r["start"][:10], r["start"][:10]) if s["kind"] in RUN_KINDS and not s.get("run_id") and s["status"] in ("planned", "missed")]
            s = next((s for s in free if r.get("event_id") and s.get("event_id") == r["event_id"]), free[0] if free else None)
            if s:
                self.s.put_session({**s, "run_id": r["id"], "status": "done"})
                self.s.put_run({**r, "session_id": s["id"]})

    def learn_paces(self):
        """Easy pace comes from recent easy runs, so planned distances match the runner and not a table."""
        p, recent = self.profile, self.s.runs(add_days(self.today, -35))
        if rules.hr_known(p):
            easy = calc.median_pace_secs(recent, p["lthr"], 70, self.limits["easy_top"])
        else:  # no threshold yet: go by the runs that were meant to be easy
            meant = [r["secs"] / r["km"] for r in recent if r.get("km") and r.get("secs") and (self.s.session(r.get("session_id") or "") or {}).get("kind") in ("easy", "long", "strides", "recovery")]
            easy = sorted(meant)[len(meant) // 2] if len(meant) >= 3 else None
        if easy and round(easy) != p["easy_pace_secs"]:
            self.s.set("profile", {**self.s.get("profile", {}), "easy_pace_secs": round(easy), **({"pace_from": "your easy runs"} if p.get("pace_from") == "estimated" else {})})

    def rpes(self):
        return {r["id"]: (self.s.feedback(r["id"]) or {}).get("rpe") for r in self.s.runs(add_days(self.today, -60))}

    def weeks(self, past=None, usual=False):
        """Real weeks from the runs. A week the runner filled in counts instead, until more runs arrive for it. `past`: not saved yet.
        `usual`: someone who joined in the middle of training trained in that week too, so for the limits it counts as a normal one."""
        out, easy = calc.weeks(self.s.runs(), self.profile["lthr"], self.limits["easy_top"], self.rpes()), self.profile["easy_pace_secs"] or 390
        for k, t in {**self.s.get("past", {}), **(past or {})}.items():
            w = out.get(k) or {"runs": 0, "km": 0, "minutes": 0, "load": 0, "longest_km": 0, "split": [0, 0, 0], "srpe": 0, "rpe_missing": 1}
            if past and k in past or w["km"] <= t.get("seen", 0) + .1:
                out[k] = {**w, "km": t["km"], "longest_km": t["longest_km"], "minutes": round(w["minutes"] * t["km"] / w["km"] if w["km"] else t["km"] * easy / 60), "typed": True}
        if usual and (t := self.s.get("joined")):
            w = out.get(t["week"]) or {"runs": 0, "km": 0, "minutes": 0, "load": 0, "longest_km": 0, "split": [0, 0, 0], "srpe": 0, "rpe_missing": 1}
            out[t["week"]] = {**w, **{k: max(w[k], t[k]) for k in ("km", "minutes")}}
        return dict(sorted(out.items()))

    def history(self, include_planned=False):
        """Real weeks as {monday: km, minutes, hard_min}. The current week can include what is still planned."""
        out = {}
        for k, w in self.weeks(usual=True).items():
            done = [s for s in self.s.sessions(k, add_days(k, 6)) if s["status"] == "done"]
            out[k] = {"km": w["km"], "minutes": w["minutes"], "hard_min": round(sum(s.get("hard_min") or 0 for s in done)) or round(w["split"][2] / 60)}
        if include_planned:
            k, t = monday(self.today), self.today
            todo = rules.week_totals([s for s in self.s.sessions(t, add_days(k, 6)) if s["status"] == "planned"])
            now = out.get(k, {"km": 0, "minutes": 0, "hard_min": 0})
            out[k] = {f: round(now[f] + todo[f], 1) for f in now}
        return out

    def recovery(self):
        return calc.recovery(self.s.wellness(add_days(self.today, -40)), self.today, self.profile, self.limits)

    def phase(self, day=None):
        if self.profile.get("goal"):
            wk, season = monday(day or self.today), self.s.get("season", [])
            return next((w["phase"] for w in season if w["week"] == wk), season[-1]["phase"] if season and season[-1]["week"] < wk else season[0]["phase"] if season else "Steady")
        return rules.phase_of(day or self.today, (self.profile.get("race") or {}).get("date"))

    def weeks_hard(self, day):
        """Hard days already done or still planned in that week."""
        m = monday(day)
        return sum(is_hard(s) for s in self.s.sessions(m, add_days(m, 6)) if s["status"] in ("planned", "done"))

    def load_now(self):
        rows = [w for w in self.s.wellness(add_days(self.today, -10)) if w.get("ctl") and w["date"] <= self.today]
        if not rows:
            return {}
        w = rows[-1]
        form = round(w["ctl"] - w["atl"], 1) if w.get("atl") is not None else None
        return {"fitness": round(w["ctl"], 1), "fatigue": round(w["atl"], 1) if w.get("atl") is not None else None, "form": form,
                "form_pct": round(100 * form / w["ctl"]) if form is not None else None, "ramp": round(w["ramp"], 1) if w.get("ramp") is not None else None}

    def srpe(self):
        """Session load, monotony and strain for the last 7 days. Says so when an RPE is missing."""
        rpe, days, gaps = self.rpes(), [0.0] * 7, 0
        for r in self.s.runs(add_days(self.today, -6), self.today):
            i = (D(self.today) - D(r["start"][:10])).days
            if rpe.get(r["id"]) and r.get("secs"):
                days[i] += calc.session_load(r["secs"] / 60, rpe[r["id"]])
            else:
                gaps += 1
        load, mono, strain = calc.monotony_strain(days)
        return {"load": load, "monotony": mono, "strain": strain, "runs_without_rpe": gaps}

    def history_flags(self):
        return rules.history_flags({k: w["km"] for k, w in self.weeks(usual=True).items()}, self.s.get("season"), monday(self.today), self.limits)

    def goal_check(self):
        """Which goal the runner's own pace supports. One answer, used by the review, the chat and the race plan."""
        p, race = self.profile, self.profile.get("race")
        if not race:
            return None
        km = race.get("km") or 42.2
        # ponytail: a straight line between easy and threshold pace, a little slow for well-trained marathoners. Replace it with the pace of real long runs at race HR once there are some.
        lo, hi = (86, 90) if km >= 40 else (92, 96) if km >= 20 else (97, 101)
        sec = round(plan.pace_at((lo + hi) / 2, p))
        goals = {g: calc.goal_secs(t) / km for g, t in p["goals"].items() if calc.goal_secs(t)}
        ok = [g for g, x in sorted(goals.items(), key=lambda i: i[1]) if x >= sec * 0.985]
        longest = max((r["km"] for r in self.s.runs(add_days(self.today, -70)) if r.get("km")), default=None)
        need = plan.longest_run(km)
        return {"race_hr": [bpm(lo, p["lthr"]), bpm(hi, p["lthr"])], "own_pace_at_race_hr": pace(sec, 1), **self.expected_range(),
                "goal_supported": f"{ok[0]} ({p['goals'][ok[0]]})" if ok else "none of the goals yet" if goals else None,
                "longest_run_km": longest, "not_proven_yet": f"The longest run is {longest:g} km. The long run should reach about {need} km before the taper." if longest and longest < need else None}

    def expected_range(self):
        r = life.expected(self)
        return {"expected_range": r["text"], "range_based_on": r["basis"], "how_sure": r["sure"]} if r else {"expected_range": None}

    def standing_flags(self):
        lim, t = self.limits, self.today
        now, out = self.load_now(), rules.overtraining(self.s.signs(add_days(t, -14)), self.s.wellness(add_days(t, -45)), t, self.profile, lim)
        out += rules.load_flags(now.get("fitness"), now.get("form"), now.get("ramp"), lim)
        if rules.hr_known(self.profile):
            out += rules.easy_share_flag(calc.easy_share(self.weeks(), t), self.phase(), lim, rules.easy_band(self.profile, self.phase()))
        s = self.srpe()
        if s["monotony"] and s["monotony"] > lim["monotony_max"] and not s["runs_without_rpe"]:
            out.append(rules.flag("monotony", "warn", "Every day looks the same", f"Monotony is {s['monotony']}. Vary hard and easy more."))
        return out

    # ---------------------------------------------------------------- talking
    def handle(self, text):
        """Everything the runner types comes through here. Their words are saved before anything else happens."""
        text = (text or "").strip()[:4000]
        if not text:
            return
        self.s.say("me", text)
        with self.lock:
            self._handle(text)

    def _handle(self, text, cleared=False):
        hits = [] if cleared else rules.red_flags(text)
        if hits:
            return self.medical_stop(text, hits)
        if self.s.get("hold"):
            return self.remind_stop()
        for sign, days in rules.find_signs(text):
            self.note_sign(sign, days, text)
        f = self.flow
        try:
            if (f or {}).get("kind") in (None, "review", "missed") and self.pain_now(text):  # sharp pain is a rule, not an opinion: no brain decides it
                self.on_pain(text, f)
            elif f:
                getattr(self, "on_" + f["kind"], self.on_open)(text, f)
            else:
                self.on_open(text)
        except BrainError as e:
            self.failed(e, text)
        finally:
            self.busy = None

    def failed(self, e, text):
        f = self.flow or {"kind": "open"}
        self.set_flow({**f, "retry": f.get("retry") or {"text": text}})
        self.say(f"{e.message} Your words are saved. Try again now, or switch brains in Settings.", kind="error", retry=True)

    def retry(self):
        f = self.flow
        if not f or not f.get("retry"):
            return
        r = f.pop("retry")
        with self.lock:
            try:
                if f["kind"] == "after_run":
                    self.set_flow(f)
                    self.read_feedback(r["text"], f) if not f.get("decided") and r.get("step") != "debrief" else self.finish(f)
                elif f["kind"] == "review":
                    self.set_flow(f)
                    self.run_review(f)
                else:
                    self.set_flow(None)
                    getattr(self, "on_" + f["kind"])(r["text"], f)
            except BrainError as e:
                self.set_flow({**(self.flow or f), "retry": r})
                self.say(f"{e.message} Your words are still saved.", kind="error", retry=True)
            finally:
                self.busy = None

    def pain_now(self, text):
        n = feedback.niggle(text)
        return bool(n and n["part"] and any(n[k] for k in rules.URGENT) and not rules.NOT_NOW.search(text))

    def in_force(self):
        """Limits that hold right now, in words a brain can't miss."""
        h, eo, t, out = self.s.get("pain_hold"), self.s.get("easy_only"), self.today, []
        if h:
            out.append(f"No running because of the {h['where']}, through {day_name(h['until'])} {h['until']}, and until the runner says it feels fine.")
        if eo and eo["until"] >= t:
            out.append(f"Easy running only until {day_name(eo['until'])} {eo['until']}. {eo['why']}")
        return out

    def note_sign(self, sign, days, words):
        for i in range(days):
            self.s.add_sign(add_days(self.today, -i), sign, words[:200])

    # ---------------------------------------------------------------- red flags: no brain past this point
    def medical_stop(self, text, hits, settings=False):
        f = self.flow or {}
        run_id = None if settings else f.get("run_id")  # words from Settings are not about the run in the chat
        msg = rules.stop_message(hits)
        if run_id:
            fb = self.s.feedback(run_id) or {"words": []}
            fb["words"] = fb.get("words", []) + [text]
            self.s.put_feedback(run_id, fb)
            self.s.put_debrief(run_id, "RunHarness", {"headline": "Stop training and see a doctor.", "stop": True, "evidence": msg, "flags": [
                rules.flag("red_flag", "stop", "Red flag", ", ".join(h["words"] for h in hits))]})
        self.s.set("hold", {"since": self.today, "what": [h["what"] for h in hits], "text": text, "flow": f, "settings": settings})
        self.set_flow(None)
        self.say(msg, kind="stop")

    def remind_stop(self):
        self.say("Training is still stopped.\n\nYou told me about " + " and ".join(self.s.get("hold")["what"]) + ", and a doctor has to look at that first. "
                 "Tell me below when a doctor has cleared you.", kind="stop")

    def lift_hold(self, how):
        h = self.s.get("hold")
        if not h:
            return
        self.s.set("hold", None)
        self.s.add_note("hold", {**h, "lifted": self.today, "how": how})
        f = h.get("flow") or {}
        if (st := self.s.get("start")) and not self.profile["onboarded"]:  # carry on with the questions; the answer is on record either way
            from . import start
            self.s.say("me", "I wasn't describing a symptom." if how == "not_a_symptom" else "A doctor has cleared me.")
            if how == "doctor":
                st["d"].update(health=f"Cleared by a doctor, {self.today}: {h['text'][:200]}", injury_prone=True)
            if st["screen"] == "question":
                start.go_on(self, st)
            self.s.set("start", st)
        elif how == "not_a_symptom":
            self.s.say("me", "I wasn't describing a symptom.")
            self.set_flow(h.get("flow") or None)
            if h.get("settings"):
                return self.say("Good to know. Then we carry on where we were.")
            with self.lock:
                self._handle(h["text"], cleared=True)
        else:
            self.s.say("me", "A doctor has cleared me.")
            self.say("Good. Start with one short easy run, and stop if anything comes back. Tell me what the doctor said about training, "
                     "and we'll plan from there.")

    # ---------------------------------------------------------------- after a run
    def start_after_run(self, run_id=None):
        if self.s.get("hold"):
            return self.remind_stop()
        self.sync()
        self.busy = None
        t = self.today
        run = self.s.run(run_id) if run_id else next((r for r in reversed(self.s.runs(add_days(t, -2), t)) if not self.s.debrief(r["id"])), None)
        if not run:
            down = [v["error"] for v in self.s.get("sync", {}).values() if not v["ok"]]
            self.set_flow({"kind": "find_run"})
            if self.no_watch():
                s = self.unlogged()
                return self.say(f"Well done. How did {'yesterday' if s['date'] < t else 'today'}'s {s['title'][0].lower() + s['title'][1:]} feel? One messy sentence is fine. Tell me the minutes if they were different." if s
                                else "Well done. How long did you run, and how did it feel? One messy sentence is fine.", kind="ask", ui="rpe", chips=["No pain"])
            return self.say(("I couldn't look for it: " + down[0] + ". " if down else "I don't see a new run yet. Your watch may still be syncing. ")
                            + "Tell me how it felt anyway, and I'll add the data when it arrives.", kind="ask", chips=["Look again"])
        self.set_flow({"kind": "after_run", "run_id": run["id"]})
        s = self.s.session(run["session_id"]) if run.get("session_id") else None
        bits = [f"{run['km']:g} km" if run.get("km") else None, hm(run["secs"] / 60) if run.get("secs") else None, f"average HR {round(run['avg_hr'])}" if run.get("avg_hr") else None]
        when = "today" if run["start"][:10] == t else "on " + day_name(run["start"][:10])
        self.say(f"Got it: {(s or run).get('title') or run['name']} {when}. {', '.join(b for b in bits if b)}.\n\nHow did it feel? One messy sentence is fine.",
                 kind="ask", ui="rpe", chips=["No pain"], run_id=run["id"])

    def no_watch(self):
        """No calendar and no watch account: what the runner says is the only record there is."""
        return not self.hub() and not (self._coros and self._coros())

    def unlogged(self):
        return next((s for d in (self.today, add_days(self.today, -1)) for s in self.s.sessions(d, d) if s["kind"] in RUN_KINDS and not s.get("run_id") and s["status"] in ("planned", "missed")), None)

    def on_find_run(self, text, f):
        self.set_flow(None)
        if text.lower().startswith("look again"):
            return self.start_after_run()
        run = self.s.put_run({"id": "wait" + self.today.replace("-", ""), "start": self.today + "T12:00:00", "name": "Run without data", "placeholder": True, "sources": []})
        if self.no_watch():  # the plan has to know that the run happened: their minutes, or else the planned ones
            s, m, k = self.unlogged(), re.search(r"\b(\d{1,3}) ?min", text.lower()), re.search(r"\b(\d{1,2}(?:[.,]\d+)?) ?(km|k|miles?)\b", text.lower())
            km = float(k[1].replace(",", ".")) * (1.609 if k[2].startswith("mi") else 1) if k else None
            mins = int(m[1]) if m and int(m[1]) >= 10 else s["minutes"] if s and not km else None
            pace_secs = s["minutes"] * 60 / s["km"] if s and s.get("km") else self.profile.get("easy_pace_secs") or 390
            if mins or km:
                run = self.s.put_run({**run, "start": (s["date"] if s else self.today) + "T12:00:00", "name": "Run, told by you" if m or k else "Run, counted as planned", "secs": round(mins * 60 if mins else km * pace_secs), "km": round(km or mins * 60 / pace_secs, 1)})
        self.link_runs()
        self.set_flow({"kind": "after_run", "run_id": run["id"]})
        self.on_after_run(text, self.flow)

    def on_after_run(self, text, f):
        fb = self.s.feedback(f["run_id"]) or {"words": []}
        fb["words"] = fb.get("words", []) + [text]
        self.s.put_feedback(f["run_id"], fb)
        self.read_feedback(text, f)

    def read_feedback(self, text, f):
        run_id, fb, waiting = f["run_id"], self.s.feedback(f["run_id"]), f.get("waiting")
        if waiting == "lessons":
            fb["lessons"] = "not given" if text.strip().lower() == "skip" else text[:500]
        if not (waiting == "lessons" and fb["lessons"] == "not given") and not (waiting and feedback.answer(fb, waiting, text)):  # pain told here counts like anywhere else
            got, done = feedback.quick(text, waiting)
            feedback.merge(fb, got)
            self.s.put_feedback(run_id, fb)  # what code could read is safe before a brain is asked
            if not done:
                d = self.think("Reading your note", feedback.SCHEMA, "Sort this note into fields.", {"note": text, "question_it_answers": waiting}, system=feedback.SYSTEM)
                got, signs, red = feedback.from_brain(d, text)
                if red:  # a brain may raise a red flag that code missed; it can never clear one
                    return self.medical_stop(text, [{"what": "a warning sign", "words": red}])
                feedback.merge(fb, got)
                for sign, days in signs:
                    self.note_sign(sign, days, text)
        if waiting in ("legs", "energy", "fueling") and not fb.get(waiting):
            fb[waiting] = text
        self.s.put_feedback(run_id, fb)
        self.next_step(f, fb)

    def next_step(self, f, fb):
        run = self.s.run(f["run_id"])
        s = self.s.session(run["session_id"]) if run.get("session_id") else {}
        past = [self.s.feedback(r["id"]) or {} for r in self.recent_runs(run)[1:6]]
        seen = lambda n: any(rules.same_place(n, o) for p in past for o in p.get("niggles") or [])
        kind = (s or {}).get("kind")
        k = feedback.missing(fb, kind in HARD_KINDS or kind == "long" or (run.get("secs") or 0) >= 75 * 60, seen, kind == "race")
        if k:
            fb["asked"] = fb.get("asked", []) + [k]
            self.s.put_feedback(f["run_id"], fb)
            self.set_flow({**f, "waiting": k})
            q, ui, chips = QUESTIONS[k]
            if k == "energy" and (m := self.recovery().get("sleep_min")):
                q = f"Your watch says you slept {hm(m)}. How was your energy?"
            return self.say(q, kind="ask", ui=ui, chips=chips, field=k)
        self.finish({**f, "waiting": None})

    def recent_runs(self, run, n=12):
        """This run and the ones before it, newest first."""
        return [r for r in reversed(self.s.runs()) if r["start"] <= run["start"]][:n]

    def finish(self, f):
        """Everything is known: decide in code, then let the brain write it up."""
        run = self.s.run(f["run_id"])
        s = self.s.session(run["session_id"]) if run.get("session_id") else None
        fb = self.s.feedback(run["id"])
        if not f.get("decided"):
            history = [self.s.feedback(r["id"]) or {} for r in self.recent_runs(run)]
            flags = rules.pain_flags(history, self.limits) + self.standing_flags() + rules.run_flags(run, s, fb, self.profile, self.limits)
            f = {**f, "flags": flags, "decision": self.decide(run, s, fb, flags), "decided": True}
            self.set_flow(f)
        if self.defer:
            return
        facts = self.run_facts(run, s, fb, f["flags"], f["decision"])
        protect = f["decision"].get("protect")

        def check(d):
            texts = [d[k] for k in ("headline", "evidence", "meaning", "flag_note", "next", "today_note")]
            if not all(d[k].strip() for k in ("headline", "evidence", "meaning", "next")):
                return "headline, evidence, meaning and next must all have text."
            if len(d["headline"]) > 90 or any(len(x or "") > 700 for x in texts):
                return "It is too long. Keep to the lengths asked for."
            if bad := ungrounded(texts, facts):
                return f"These numbers are not in FACTS: {', '.join(dict.fromkeys(bad))}. Use only numbers from FACTS, or leave them out."
            if protect and any(rules.asserted(x or "", PUSH) for x in texts):
                return "It encourages training against an active limit. Support the decision in FACTS."

        try:
            d = self.think("Writing your debrief", prompts.DEBRIEF, prompts.DEBRIEF_TASK, facts, check)
        except BrainError as e:
            self.set_flow({**f, "retry": {"step": "debrief", "text": ""}})
            extra = f["decision"]["text"]
            self.say(f"{e.message} Your feedback is saved." + (f"\n\nThis part doesn't need the AI: {extra}" if extra else ""), kind="error", retry=True)
            if f["decision"].get("proposal"):
                self.say("Your call:", kind="proposal", proposal=f["decision"]["proposal"])
            return
        note = None
        if d["change"]["action"] != "none" and not protect and not f["decision"]["text"]:
            ok, note, pid = self.change(d["change"], d["change"].get("why") or "")
            f["decision"].update(text=note if ok else "", proposal=pid)
        nxt = self.next_session()
        if protect or note is not None:
            d["next"] = " ".join(x for x in (f["decision"]["text"], self.next_line(nxt) if not f["decision"].get("proposal") else "") if x)
        data = {**{k: d[k] for k in ("headline", "evidence", "meaning", "flag_note", "next", "today_note")}, "flags": f["flags"], "decision": f["decision"], "next_session": nxt,
                "missing": facts["missing"]}
        self.s.put_debrief(run["id"], self.brain().label, data)
        self.set_flow(None)
        self.say(d["headline"], kind="debrief", run_id=run["id"], proposal=f["decision"].get("proposal"))
        self.test_result(run, s)
        if not protect:
            life.watch_pattern(self)

    def decide(self, run, s, fb, flags):
        """What the limits require after this run. Protective steps come first, and only one of them applies."""
        lim, t = self.limits, self.today
        keys = {x["key"]: x for x in flags}
        if p := keys.get("pain_urgent") or keys.get("pain_streak"):
            n = max(fb["niggles"], key=lambda n: sum(bool(n.get(k)) for k in rules.URGENT))
            return self.pain_rest(rules.place(n), p, urgent=p["key"] == "pain_urgent")
        if o := keys.get("overtraining"):
            return self.easy_only(o)
        rec, soon = self.recovery(), self.next_hard(2)
        if rec["state"] == "easy" and soon and soon["date"] <= add_days(t, 1):
            return self.auto(soon, {"kind": "easy", "minutes": min(soon["minutes"], 45)}, f"Your recovery score is {rec['score']:g}, so {day_name(soon['date'])} is now easy.", True)
        if s and is_hard(s) and ((fb.get("rpe") or 0) >= 9 or "kick" in keys) and (soon := self.next_hard(3)):
            why = "You went close to your limit today" if (fb.get("rpe") or 0) >= 9 else "You kicked at the end today"
            return self.auto(soon, {"kind": "easy", "minutes": min(soon["minutes"], 45)}, f"{why}, so {day_name(soon['date'])} is now easy.", True)
        return {"text": "", "proposal": None, "protect": False}

    def next_hard(self, days):
        return next((x for x in self.coming(days) if is_hard(x) and x["kind"] != "race"), None)

    def auto(self, s, change, text, protect):
        """A small change: do it and tell."""
        self.apply([{"date": s["date"], "before": s, "after": self.reshape(s, **change)}])
        return {"text": text, "proposal": None, "protect": protect}

    def pain_rest(self, where, fl, urgent):
        lim, t = self.limits, self.today
        n = lim["pain_days_off"]
        days = [add_days(t, i) for i in range(1, n + 1)]
        changes = []
        for d in days:
            todo = [s for s in self.s.sessions(d, d) if s["status"] == "planned" and s["kind"] != "rest"]
            changes += [{"date": d, "before": s, "after": None} for s in todo] or [{"date": d, "before": None, "after": None}]
        first = next((s for s in self.coming(14) if s["date"] > days[-1] and s["kind"] in RUN_KINDS and s["kind"] != "race"), None)
        if first and (first["kind"] != "easy" or first["minutes"] > 30):
            changes.append({"date": first["date"], "before": first, "after": self.reshape(first, kind="easy", minutes=30, note=f"Only if the {where} feels fine that morning. Stop if it hurts.")})
        if urgent:  # the hold starts now; only the calendar waits for an OK
            self.s.set("pain_hold", {"from": t, "until": days[-1], "where": where})
        for p in self.s.proposals("pending"):
            if p["kind"] == "pain":
                self.s.put_proposal({**p, "status": "replaced"})
        p = self.s.put_proposal({"kind": "pain", "title": f"{n} days fully off for your {where}", "reason": fl["evidence"], "changes": changes, "flags": [fl], "where": where, "until": days[-1]})
        text = (f"{fl['evidence'].split('.')[0]}, so no running on {where if where == 'that spot' else 'the ' + where} from now. " if urgent else "") \
            + f"I propose {n} days fully off, {day_name(days[0])} to {day_name(days[-1])}, then we reassess. If it isn't clearly better by then, see a physio. " + ("The stop counts now. The calendar change waits for your OK." if urgent else "Nothing changes until you say yes.")
        return {"text": text, "proposal": p["id"], "protect": True}

    def hold_line(self):
        h = self.s.get("pain_hold")
        return (f"No running on the {h['where']} through {day_name(h['until'])}. After that, a run happens only if it feels fine that morning. "
                "If it isn't clearly better by then, see a physio.")

    def hold_blocks(self, sessions):
        """Stops that are in force block sessions here, once, for every way a session can get on the plan."""
        run = [s for s in sessions if s["kind"] in RUN_KINDS]
        if h := self.s.get("hold"):
            return [rules.flag("hold", "block", "Training is stopped", "A doctor has to clear you first.")] if sessions else []
        h, eo, out = self.s.get("pain_hold"), self.s.get("easy_only"), []
        if h and (bad := [s for s in run if s["date"] <= h["until"]]):
            out.append(rules.flag("pain_hold", "block", "A run on a rest day", f"The {h['where']} needs full rest through {day_name(h['until'])}, and {bad[0]['title']} is on {day_name(bad[0]['date'])}."))
        if h and (bad := [s for s in run if (is_hard(s) or s["kind"] == "long") and s["kind"] != "race" and h["until"] < s["date"] <= add_days(h["until"], 3)]):
            out.append(rules.flag("pain_hold", "block", "Too hard, too soon", f"{bad[0]['title']} on {day_name(bad[0]['date'])} comes right after the rest for your {h['where']}. An easy run without pain comes first."))
        if eo and (bad := [s for s in run if is_hard(s) and s["kind"] != "race" and s["date"] <= eo["until"]]):
            out.append(rules.flag("easy_only", "block", "Hard session while you're on easy only", f"{bad[0]['title']} on {day_name(bad[0]['date'])}. {eo['why']}"))
        return out

    def within_hold(self, s):
        """A drafted session as a pain stop allows it: easy and short right after the rest, nothing during it."""
        if self.hold_blocks([s]):
            s = self.reshape(s, kind="easy", minutes=min(s["minutes"], 30))
        return None if self.hold_blocks([s]) else s

    def easy_only(self, fl):
        until = add_days(self.today, self.limits["easy_only_days"])
        self.s.set("easy_only", {"until": until, "why": fl["evidence"]})
        hard = [s for s in self.coming(self.limits["easy_only_days"]) if is_hard(s) and s["kind"] != "race"]
        self.apply([{"date": s["date"], "before": s, "after": self.reshape(s, kind="easy", minutes=min(s["minutes"], 45))} for s in hard])
        did = " and ".join(f"{day_name(s['date'])}'s {s['title']}" for s in hard)
        return {"text": f"Easy running only until {day_name(until)}. " + (f"I turned {did} into easy running." if hard else "Nothing hard was planned in that time."),
                "proposal": None, "protect": True}

    def coming(self, days=14):
        t = self.today
        return [s for s in self.s.sessions(t, add_days(t, days)) if s["status"] == "planned" and s["kind"] != "rest"]

    def next_session(self):
        return next((s for s in self.coming(14) if s["kind"] in RUN_KINDS), None)

    def next_line(self, s):
        if not s:
            return "Nothing is planned after this yet."
        when = "Today" if s["date"] == self.today else "Tomorrow" if s["date"] == add_days(self.today, 1) else day_name(s["date"])
        return f"{when}: {s['title']}" + (f", HR {s['hr_cap']} or lower." if s.get("hr_cap") else ".")

    # ---------------------------------------------------------------- facts for the brain
    def person(self):
        """Who this runner is, so that advice fits them and not just their numbers."""
        p, g = self.profile, self.profile.get("goal")
        return {k: v for k, v in {"goal": g and planner.goal_line(g), "experience": p.get("level"), "why_they_run": p.get("why"), "what_gets_in_the_way": p.get("block"), "agreed_answer_to_that": life.if_then(p.get("block")), "asked_to_plan_around": p.get("extras")}.items() if v}

    def brief(self, s):
        return s and {k: v for k, v in {"session_id": s["id"], "date": s["date"], "weekday": day_name(s["date"]), "title": s["title"], "kind": KINDS[s["kind"]], "minutes": s["minutes"],
                                        "km": s["km"], "hr_cap": s.get("hr_cap"), "intent": s.get("intent"), "status": s["status"]}.items() if v not in (None, "")}

    def run_line(self, r):
        """One earlier run in a line of facts, for comparisons and trends."""
        fb, deb = self.s.feedback(r["id"]) or {}, self.s.debrief(r["id"]) or {}
        s = self.s.session(r["session_id"]) if r.get("session_id") else None
        reps = rules.reps_of(r)
        return {k: v for k, v in {
            "date": r["start"][:10], "weekday": day_name(r["start"][:10]), "title": (s or {}).get("title") or r["name"], "km": r.get("km"), "minutes": round(r["secs"] / 60) if r.get("secs") else None,
            "pace": pace(r.get("secs"), r.get("km")), "avg_hr": r.get("avg_hr") and round(r["avg_hr"]),
            "reps": [f"{l['pace']} at HR {round(l['avg_hr'])}" for l in reps if l.get("pace") and l.get("avg_hr")] or None,
            "rpe": fb.get("rpe"), "runner_said": " / ".join(fb.get("words") or [])[:300] or None, "verdict": deb.get("headline")}.items() if v}

    def run_facts(self, run, s, fb, flags, decision):
        lim, rec = self.limits, self.recovery()
        reps, missing = rules.reps_of(run), []
        actual = {"km": run.get("km"), "minutes": round(run["secs"] / 60) if run.get("secs") else None, "pace": pace(run.get("secs"), run.get("km")),
                  "avg_hr": run.get("avg_hr") and round(run["avg_hr"]), "max_hr": run.get("max_hr") and round(run["max_hr"]), "hr_drift_pct": run.get("decoupling") and round(run["decoupling"], 1),
                  "reps": [{"pace": l["pace"], "hr": l.get("avg_hr") and round(l["avg_hr"]), "minutes": round(l["secs"] / 60, 1)} for l in reps]}
        for k, name in (("km", "distance"), ("avg_hr", "heart rate")):
            if not actual[k]:
                missing.append(name)
        if not s:
            missing.append("a planned session to compare with")
        if rec["score"] is None:
            missing.append("recovery score, because there is not enough data on " + ", ".join(rec["missing"]))
        if not rec["sleep_min"]:
            missing.append("last night's sleep")
        if fb.get("rpe") is None:
            missing.append("RPE")
        done = self.weeks()
        t3 = [{"week_of": k, "km": w["km"], "time": hm(w["minutes"]), "runs": w["runs"]} for k, w in list(done.items())[-4:]]
        similar = [self.run_line(r) for r in self.recent_runs(run, 30)[1:] if s and r.get("session_id") and (self.s.session(r["session_id"]) or {}).get("kind") == s["kind"]][:3]
        compare = self.compare(run, s, reps)
        return {"today": self.today, "weekday": day_name(self.today), "run_date": run["start"][:10], "run_weekday": day_name(run["start"][:10]), "phase": self.phase(), "person": self.person(),
                "planned": self.brief(s), "actual": actual, "plan_vs_actual": compare,
                "runner": {"own_words": fb.get("words"), "rpe": fb.get("rpe"), "legs_body": fb.get("legs"), "energy_sleep": fb.get("energy"), "fueling": fb.get("fueling"), **({"race_lessons": fb["lessons"]} if fb.get("lessons") else {}),
                           "pain": "none" if fb.get("pain_free") else [{k: v for k, v in n.items() if v not in (None, False)} for n in fb.get("niggles") or []]},
                "watch_note": (run.get("note") or "")[:500] or None,
                "recovery": {k: rec[k] for k in ("score", "state", "hrv7", "hrv_base", "hrv_low", "rhr7", "rhr_base", "sleep_min", "missing")} | {"sleep": rec["sleep_min"] and hm(rec["sleep_min"])},
                "earlier_similar_sessions": similar, "last_weeks": t3, "load": self.load_now(),
                "easy_share_3_weeks_pct": calc.easy_share(done, self.today) if rules.hr_known(self.profile) else None, "flags": flags, "old_injuries": self.profile["injuries"], "decision": decision["text"] or "No change to the plan.",
                "next_session": self.brief(self.next_session()), "coming_sessions": [self.brief(x) for x in self.coming(9)], "missing": missing}

    def compare(self, run, s, reps):
        out = {}
        if not s or not run.get("secs"):
            return out
        out["minutes"] = f"{round(run['secs'] / 60)} run, {round(s['minutes'])} planned"
        if run.get("km"):
            out["km"] = f"{run['km']:g} run, {s['km']:g} planned"
        want = (s.get("shape") or {}).get("reps")
        if want:
            out["reps"] = f"{len(reps)} of {want} done" if reps else "laps are missing, so reps can't be checked"
        if reps and s.get("hr_cap"):
            over = [r for r in reps if r.get("avg_hr") and r["avg_hr"] > s["hr_cap"]]
            out["hr_cap"] = f"cap {s['hr_cap']}, " + (f"{len(over)} reps above it" if over else "every rep at or under it")
        elif run.get("avg_hr") and s.get("hr_cap"):
            gap = s["hr_cap"] - round(run["avg_hr"])
            out["hr_cap"] = f"cap {s['hr_cap']}, average {abs(gap)} bpm {'under' if gap >= 0 else 'over'} it"
        prev = next((r for r in self.recent_runs(run, 30)[1:] if r.get("session_id") and (self.s.session(r["session_id"]) or {}).get("kind") == s["kind"]), None)
        old = rules.reps_of(prev) if prev else []
        if reps and old and all(r.get("km") and r.get("avg_hr") for r in reps + old):
            mean = lambda rows: (sum(r["secs"] for r in rows) / sum(r["km"] for r in rows), sum(r["avg_hr"] for r in rows) / len(rows))
            (p1, h1), (p0, h0) = mean(reps), mean(old)
            dp, dh = round(p0 - p1), round(h1 - h0)
            out["against_last_time"] = (f"reps {abs(dp)} s per km {'faster' if dp > 0 else 'slower'}" if dp else "reps at the same pace") + (
                f", average HR {abs(dh)} bpm {'higher' if dh > 0 else 'lower'}" if dh else ", at the same average HR") + f", compared with {day_name(prev['start'][:10])} {prev['start'][:10]}"
        return out

    # ---------------------------------------------------------------- changing the plan
    def write(self, s):
        """Put one session on the calendar when that is allowed. Never raises: the reason is kept on the session."""
        hub = self.hub()
        if not hub or not self.s.get("calendar_ok"):
            return self.s.put_session({**s, "sync": "local"})
        try:
            s = {**s, "event_id": hub.write(s), "sync": "written", "sync_error": None}
        except HubError as e:
            s = {**s, "sync": "error", "sync_error": str(e)}
        return self.s.put_session(s)

    def drop(self, s, why=""):
        hub = self.hub()
        s = {**s, "status": "dropped", "why": why}
        if s.get("event_id") and s["origin"] == "runharness" and hub and self.s.get("calendar_ok"):
            try:
                hub.delete(s)
                s.update(event_id=None, sync="local")
            except HubError as e:
                s.update(sync="error", sync_error=str(e))
        elif s["origin"] == "calendar":
            s["sync_error"] = "It was made outside RunHarness, so delete it yourself in Intervals.icu."
        return self.s.put_session(s)

    def apply(self, changes, why=""):
        """Save changes, then write them to the calendar. Returns what still needs the runner's attention."""
        out = []
        for c in changes:
            b, a = c.get("before"), c.get("after")
            if b and (self.s.session(b["id"]) or {}).get("status") == "done":  # run since this was proposed
                continue
            if a and b and b["origin"] == "calendar":
                # Someone else's event stays untouched: ours is a new one, and the runner removes the old
                out.append(self.drop(b, why))
                if a["id"] == b["id"]:
                    a = {**a, "id": plan.new_id(), "event_id": None, "origin": "runharness", "sync": "local"}
            if a:
                out.append(self.write({**a, "status": "planned"}))
            elif b:
                out.append(self.drop(b, why))
        return [s for s in out if s.get("sync_error")]

    def change(self, ch, why, given=False, asked=False):
        """One requested change, checked by code. Returns (ok, text, proposal id). `given`: it can't happen anyway, so there is nothing to approve.
        `asked`: the runner's own wish, so a limit in the way becomes a warning they can overrule."""
        if asked and ch["action"] in ("set", "week_km"):
            m = ch.get("to_date") or ""
            r = life.week_target(self, monday(m), ch["km"], ask=True) if ch["action"] == "week_km" and re.fullmatch(r"\d{4}-\d\d-\d\d", m) and ch.get("km") else \
                life.edit(self, {"id": ch.get("session_id"), "date": ch.get("to_date"), **{k: ch.get(k) for k in ("kind", "km", "minutes", "reps", "work_min", "rest_min")}}, ask=True)
            return (True, "That carries a risk, so have a look first." if r["risk"] else "Here is what it changes.", r["proposal"]) if r["ok"] else (False, r["why"], None)
        s, t, lim = self.s.session(ch.get("session_id") or ""), self.today, self.limits
        if not s or s["status"] not in ("planned", "missed"):
            return False, "I couldn't match that to a planned session, so I left the plan alone.", None
        act, name = ch["action"], f"{day_name(s['date'])}'s {s['title']}"
        after = None
        if act == "ease":
            if s["kind"] in ("easy", "recovery", "strides", "runwalk") and not ch.get("minutes"):  # already easy, so easier means shorter
                after = self.reshape(s, kind="runwalk" if s["kind"] == "runwalk" else "easy", minutes=max(min(s["minutes"], 20), 5 * round(.7 * s["minutes"] / 5)))
            else:
                after = self.reshape(s, kind="easy", minutes=min(s["minutes"], ch.get("minutes") or s["minutes"], 60))
            text, title = f"{name} is now {after['title'].lower()}.", f"Turn {name} into {after['title'].lower()}"
        elif act == "shorten":
            m = ch.get("minutes")
            if not m or not 15 <= m < s["minutes"]:
                return False, "That wouldn't make it shorter, so I left it alone.", None
            after = self.reshape(s, minutes=m)
            text, title = f"{name} is now {round(after['minutes'])} min.", f"Shorten {name} to {round(after['minutes'])} min"
        elif act == "move":
            to = ch.get("to_date") or ""
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", to) or not t <= to <= add_days(t, 21):
                return False, "I need a day in the next three weeks to move it to.", None
            if stop := self.hold_blocks([{**s, "date": to}]):
                return False, f"{stop[0]['evidence']} Pick a later day.", None
            if stop := life.pain_first(self, [{**s, "date": to}]):
                return False, stop, None
            clash = [x for x in self.s.sessions(to, to) if x["status"] == "planned" and x["kind"] in RUN_KINDS and x["id"] != s["id"]]
            if clash:
                return False, f"{day_name(to)} already has {clash[0]['title']}, so I left {name} where it is.", None
            after = {**s, "date": to}
            text, title = f"{name} moves to {day_name(to)}.", f"Move {name} to {day_name(to)}"
        elif act == "rest":
            text, title = f"{name} is dropped. We don't make up the volume.", f"Drop {name}"
        else:
            return False, "I couldn't work that change out, so I left the plan alone.", None
        wk = sorted({monday(s["date"]), monday(after["date"]) if after else monday(s["date"])})
        before_all = [x for x in self.s.sessions(add_days(wk[0], -1), add_days(wk[-1], 7)) if x["status"] in ("planned", "done")]
        after_all = [x for x in before_all if x["id"] != s["id"]] + ([{**after, "status": "planned"}] if after else [])
        key = lambda f: (f["key"], f["evidence"])
        new = [f for f in rules.structure_flags(after_all) if key(f) not in {key(x) for x in rules.structure_flags(before_all)}]
        if new and asked:
            r = life.own(self, [{"date": s["date"], "before": s, "after": after}], title, ask=True)
            return (True, "That carries a risk, so have a look first.", r["proposal"]) if r["ok"] else (False, r["why"], None)
        if new:
            return False, f"I can't do that: {new[0]['title'].lower()}. {new[0]['evidence']} Pick another day, or I can make it easy.", None
        big = []
        for w in wk:
            inside = lambda xs: [x for x in xs if monday(x["date"]) == w]
            big += rules.big_change(inside(before_all), inside(after_all), lim)
        changes = [{"date": s["date"], "before": s, "after": after}]
        if big and not given:
            p = self.s.put_proposal({"kind": "change", "title": title, "reason": f"I'm asking first because {', and '.join(dict.fromkeys(big))}." + (f" {why}" if why else ""), "changes": changes, "flags": []})
            return True, f"I'd like to {title[0].lower() + title[1:]}. It's a big change, so it waits for your OK.", p["id"]
        left = self.apply(changes, why)
        return True, text + (" " + left[0]["sync_error"] if left else ""), None

    def room_for(self, s):
        """The nearest day this week that can take a missed session without breaking the structure, or None."""
        m, busy = monday(s["date"]), {x["date"] for x in self.s.sessions(monday(s["date"]), add_days(monday(s["date"]), 6)) if x["kind"] in RUN_KINDS and x["status"] in ("planned", "done")}
        busy |= {r["start"][:10] for r in self.s.runs(m)}
        around = [x for x in self.s.sessions(add_days(m, -1), add_days(m, 7)) if x["status"] in ("planned", "done") and x["id"] != s["id"]]
        rest = (self.s.get("pain_hold") or {}).get("until", "")
        days = [d for i in range(7) if (d := add_days(m, i)) >= self.today and d != s["date"] and d not in busy and d > rest]
        before = {f["evidence"] for f in rules.structure_flags(around)}
        return next((d for d in sorted(days, key=lambda d: (abs((D(d) - D(s["date"])).days), d < s["date"]))
                     if not [f for f in rules.structure_flags(around + [{**s, "date": d, "status": "planned"}]) if f["evidence"] not in before]), None)

    def approve(self, pid, sure=False):
        """The runner's yes. `sure`: they read the risk of a week past a limit and want it anyway. Stops for pain or health still hold."""
        with self.lock:
            p = self.s.proposal(pid)
            if not p or p["status"] != "pending" and not (sure and p["status"] == "blocked" and p["kind"] == "week"):
                return {"ok": False, "why": "This was already decided." if p else "I can't find that proposal."}
            if self.s.get("hold"):
                return {"ok": False, "why": "Training is stopped. A doctor has to clear you first."}
            if p["kind"] in ("week", "change", "test"):  # limits and stops may have changed since it was written
                after = [c["after"] for c in p["changes"] if c["after"]]
                blocks = [f for f in (self.check_week(p["week"], after) if p["kind"] == "week" and not sure else self.hold_blocks(after)) if f["level"] == "block"]
                if blocks:
                    self.s.put_proposal({**p, "status": "blocked", "flags": blocks})
                    return {"ok": False, "why": blocks[0]["evidence"]}
                if stop := life.pain_first(self, after):  # still pending: it can be approved once the pain is answered
                    return {"ok": False, "why": stop}
            left = []
            if p["kind"] == "plan":
                if why := life.approve(self, p):
                    return {"ok": False, "why": why}
                self.push()
            if p["kind"] in ("week", "pain", "change", "test"):
                left = self.apply(p["changes"], p["title"])
            if p.get("keep"):
                life.keep_week(self, p["keep"])
            if p["kind"] == "pain":
                self.s.set("pain_hold", {"from": self.today, "until": p["until"], "where": p["where"]})
            if p.get("profile"):
                self.s.set("profile", {**self.s.get("profile", {}), **p["profile"]})
            if p.get("limits"):
                self.s.set("limits", {**self.s.get("limits", {}), **p["limits"]})
            if p.get("season"):
                self.s.set("season", p["season"])
            self.s.put_proposal({**p, "status": "approved", "decided": self.today})
            ask_first = bool(self.hub()) and not self.s.get("calendar_ok") and any(c.get("after") for c in p.get("changes", []))
            where = "It's saved here. Your calendar is untouched until you allow writing to it." if ask_first else \
                "It's saved here, and part of it isn't on your calendar yet: " + left[0]["sync_error"] if left else \
                "It's on your calendar, and I read it back to check." if self.hub() and p.get("changes") else "It's saved."
            self.say(f"Approved: {p['title']}. {where}", kind="decided", calendar_question=ask_first)
            return {"ok": True, "calendar_question": ask_first, "problems": [s["sync_error"] for s in left]}

    def reject(self, pid):
        with self.lock:
            p = self.s.proposal(pid)
            if not p or p["status"] not in ("pending", "blocked"):
                return {"ok": False, "why": "This was already decided."}
            self.s.put_proposal({**p, "status": "rejected", "decided": self.today})
            hold = self.s.get("pain_hold")
            tail = (f" My advice stays the same: rest the {p['where']}." + (" The stop still counts until you tell me it's gone." if hold else "")) if p["kind"] == "pain" else ""
            if p["kind"] == "week" and p.get("review"):
                old = next((n for n in self.s.notes("review") if n["id"] == p["review"]), {})
                self.set_flow({"kind": "review", "stress": old.get("stress") or "", "turned_down": [f"{c['after']['title']} on {day_name(c['date'])}" for c in p["changes"] if c["after"]]})
                self.say("Okay, nothing changes. What doesn't fit? I'll plan it again.", kind="ask", chips=["Too much", "Too little", "Wrong days", "Leave it for now"])
                return {"ok": True, "ask": True}
            self.say(f"Okay, no change. Your plan stays as it was.{tail}", kind="decided")
            return {"ok": True}

    def push(self):
        """Write everything that isn't on the calendar yet. Safe to repeat: each session has one fixed id there."""
        self.busy = "Writing to your calendar"
        bad = []
        for s in self.coming(28):
            if s["origin"] == "runharness" and s["sync"] != "written":
                s = self.write(s)
                if s.get("sync_error"):
                    bad.append(s["sync_error"])
        for s in self.s.sessions(self.today, add_days(self.today, 28)):
            if s["status"] == "dropped" and s.get("event_id") and s["origin"] == "runharness":
                self.drop(s, s.get("why", ""))
        self.busy = None
        return bad

    def reassess(self, better):
        h = self.s.get("pain_hold")
        if not h:
            return
        if better:
            self.s.set("pain_hold", None)
            self.s.say("me", f"The {h['where']} feels fine now.")
            self.say(f"Good. Next run is a short, easy test for the {h['where']}. Stop if it comes back. {self.next_line(self.next_session())}")
        else:
            until = add_days(self.today, self.limits["pain_days_off"])
            self.s.set("pain_hold", {**h, "until": until})
            self.s.say("me", f"The {h['where']} still hurts.")
            self.say(f"Then no running yet. It still hurts after rest, so see a physio before you run on it. I'll ask again on {day_name(until)}.")

    # ---------------------------------------------------------------- real life
    def start_missed(self):
        """One tap: I missed a run. The reason decides, and nothing is ever made up."""
        if self.s.get("hold"):
            return self.remind_stop()
        lost = life.missed_now(self)
        s = lost[-1] if lost else next((x for x in self.coming(1) if x["kind"] in RUN_KINDS), None)
        if not s:
            return self.say("I don't see a planned run that you missed. If something else is in the way, just tell me.", kind="answer")
        names = " and ".join(f"{day_name(x['date'])}'s {x['title']}" for x in lost[-3:]) or f"{day_name(s['date'])}'s {s['title']}"
        self.set_flow({"kind": "missed", "session_id": s["id"], "said": f"I missed {names}."})
        self.say(f"No problem. {names}: what got in the way?", kind="ask", chips=["Life got busy", "Too tired", "Sick", "Pain", "Too hot"])

    def start_unwell(self):
        if self.s.get("hold"):
            return self.remind_stop()
        life.drop_workouts(self)
        self.set_flow({"kind": "unwell"})
        self.say("Thanks for telling me. What kind of not great?", kind="ask", chips=["Tired", "Sick", "Pain"])

    def on_unwell(self, text, f):
        why = life.reason_in(text)
        s = self.next_session()
        if why == "pain":
            self.set_flow({"kind": "pain"})
            return self.say("Sorry to hear that. Is it sharp, getting worse as you run, or changing your stride? Tell me where it is, too.", kind="ask")
        if why not in ("tired", "sick") or not s:
            self.set_flow(None)
            return self.say("Then take it as it comes today. Nothing is planned that you'd have to change.", kind="answer") if not s else self.on_open(text)
        self.on_missed(text, {"kind": "missed", "session_id": s["id"], "said": "I'm not feeling 100%.", "ahead": True})

    def on_days(self, text, f):
        from .start import days_in
        self.set_flow(None)
        days = days_in(" " + text.lower() + " ")
        if len(days) < 2:
            return self.on_open(text)
        life.say_replan(self, life.days_changed(self, days), "", "Here is the plan on your new days.")

    def on_away(self, text, f):
        self.set_flow(None)
        mode = "none" if "no" in text.lower().split() else "easy" if "easy" in text.lower() else "normal"
        life.say_replan(self, life.away(self, f["from"], f["to"], mode), "", "Here is how the weeks around it would look.")

    # ---------------------------------------------------------------- weekly review
    def review_week(self):
        """The week a review plans: this week on a Monday or Tuesday with nothing planned, otherwise the next one."""
        t, m = self.today, monday(self.today)
        return m if D(t).weekday() <= 1 and not self.coming((D(add_days(m, 6)) - D(t)).days) else add_days(m, 7)

    def after_race(self, week):
        """Why this week can't be planned yet: `life.race_over` plans the weeks after a race once it is done. None before the race."""
        g = self.profile.get("goal") or {}
        if g.get("kind") in ("race", "start") and g.get("date") and week > g["date"]:
            if g["date"] < self.today:
                return "You've just had your race, so easy recovery weeks come first. Open Today, and I'll set them up."
            return "Your race comes before that week, so there's nothing to plan after it yet. Easy recovery weeks come first, and I'll set them up once the race is done."

    def race_first(self):
        if why := self.after_race(self.review_week()):
            self.set_flow(None)
            self.say(why)
        return bool(why)

    def start_review(self):
        if self.s.get("hold"):
            return self.remind_stop()
        if self.race_first():
            return
        self.set_flow({"kind": "review", "waiting": "stress"})
        self.say("Before I look at your weeks: what went well, what got in the way, and what's coming up? Work, travel, late nights, anything.", kind="ask", chips=["Normal week, nothing special"])

    def on_review(self, text, f):
        if f.get("turned_down"):
            if text.lower().startswith("leave it"):
                self.set_flow(None)
                return self.say("Fine. Your plan stays as it was.")
            text = f"{f['stress']} (I turned down this week: {', '.join(f['turned_down'])}. What didn't fit: {text})"
        self.set_flow({"kind": "review", "stress": text})
        self.sync()
        self.run_review(self.flow)

    def check_week(self, week, sessions):
        hist = {k: v for k, v in self.history(include_planned=True).items() if k < week}
        w = add_days(monday(self.today), 7)
        while w < week:  # a week further ahead is compared with the planned ones before it
            if (tot := rules.week_totals([s for s in self.s.sessions(w, add_days(w, 6)) if s["status"] == "planned"]))["runs"]:
                hist[w] = tot
            w = add_days(w, 7)
        done = [s for s in self.s.sessions(add_days(week, -1), add_days(week, 7)) if s["status"] == "done" or (s["status"] == "planned" and monday(s["date"]) != week)]
        all_ = sessions + [s for s in done if monday(s["date"]) == week]
        row = next((r for r in self.s.get("season", []) if r["week"] == week), {}) if self.profile.get("goal") else {}
        flags = rules.week_flags(week, all_, hist, self.limits, row.get("usual"))
        if self.profile.get("goal"):
            longest = max([w["longest_km"] for k, w in self.weeks().items() if add_days(week, -28) <= k < week]
                          + [s["km"] for s in self.s.sessions(self.today, add_days(week, -1)) if s["status"] == "planned" and s["kind"] in RUN_KINDS and not s.get("main")] or [0])
            flags += planner.week_rules(self.profile, self.limits, all_, longest or None, row.get("phase"))
        edge = [f for f in rules.structure_flags(sessions + done) if f not in flags]
        return flags + edge + self.hold_blocks(sessions)

    def build_week(self, week, rows, draft=()):
        out = []
        for r in rows:
            if not (re.fullmatch(r"\d{4}-\d\d-\d\d", r["date"]) and week <= r["date"] <= add_days(week, 6)):
                raise ValueError(f"{r['date']} is not in the week of {week}.")
            kind = r["kind"]
            if kind == "rest":
                continue
            same = next((s for s in draft if s["date"] == r["date"] and s["kind"] == kind and abs(s["minutes"] - (r.get("minutes") or 0)) < 1 and (s["shape"].get("reps") or 0) == (r.get("reps") or 0)), None)
            if same:  # unchanged: keep it as code built it
                out.append(same)
                continue
            if kind in workout.REP_KINDS and not (r.get("reps") and r.get("work_min")):
                raise ValueError(f"{KINDS[kind]} on {r['date']} needs reps and work_min.")
            if not (10 <= (r.get("minutes") or 0) <= 300 or kind in workout.REP_KINDS):
                raise ValueError(f"{KINDS[kind]} on {r['date']} needs 10 to 300 minutes.")
            out.append(self.make(r["date"], kind, r.get("minutes") or 0, int(min(r.get("reps") or 0, 20)), min(r.get("work_min") or 0, 60), min(r.get("rest_min") or 0, 15), note=r.get("note") or ""))
        if not out:
            raise ValueError("The week has no sessions.")
        return sorted(out, key=lambda s: s["date"])

    def propose_week(self, week, sessions, reason="", extra=None):
        """Turn sessions into a before/after proposal. A week that breaks a limit is stored as blocked and can't be approved."""
        old = [s for s in self.s.sessions(max(week, self.today), add_days(week, 6)) if s["status"] == "planned"]
        free, changes = list(old), []
        for n in sessions:
            b = next((x for x in free if x["date"] == n["date"] and (x["kind"] == "strength") == (n["kind"] == "strength")), None)
            if b:
                free.remove(b)
                if b["origin"] == "runharness":  # same day, same entry: the calendar gets an update, not a second workout
                    n = {**n, "id": b["id"], "event_id": b.get("event_id"), "sync": b["sync"]}
            changes.append({"date": n["date"], "before": b, "after": n})
        changes += [{"date": b["date"], "before": b, "after": None} for b in free]
        flags = self.check_week(week, sessions)
        blocked = any(f["level"] == "block" for f in flags)
        tot, hist = rules.week_totals(sessions), {k: v for k, v in self.history(include_planned=True).items() if k < week}
        base, name = rules.base_week({k: v["km"] for k, v in hist.items()}, week, self.limits)
        up = calc.pct_change(tot["km"], (hist.get(base) or {}).get("km"))
        for p in self.s.proposals("pending"):  # a newer version replaces the older one
            if p["kind"] == "week" and p["week"] == week:
                self.s.put_proposal({**p, "status": "replaced"})
        summary = f"{tot['km']:g} km and {hm(tot['minutes'])} on feet" + (f", {up:+.0f}% on {name}" if up is not None else "")
        return self.s.put_proposal({"kind": "week", "status": "blocked" if blocked else "pending", "week": week, "title": f"Week of {D(week).day} {D(week):%B}",
                                    "summary": summary, "reason": reason, "changes": sorted(changes, key=lambda c: c["date"]), "flags": flags, "totals": tot, **(extra or {})})

    def review_facts(self, week, stress):
        t, lim, done = self.today, self.limits, self.weeks()
        hist = {k: v for k, v in self.history(include_planned=True).items() if k < week}
        target, down = plan.next_target(week, hist, lim, self.s.get("season"))
        base_key, base_name = rules.base_week({k: v["km"] for k, v in hist.items()}, week, lim)
        base = hist.get(base_key) or {}
        lastq = next(({"reps": x["shape"]["reps"], "work_min": x["shape"]["work_min"], "rest_min": x["shape"]["rest_min"]} for x in reversed(self.s.sessions(add_days(t, -28), t))
                      if x["kind"] == "sub_t" and x["status"] == "done" and (x.get("shape") or {}).get("reps")), None)
        eo, row = self.s.get("easy_only"), next((r for r in self.s.get("season", []) if r["week"] == week), {})
        why_down = None if not down else "The season plan has a lighter week here." if row.get("down") else f"It isn't in the season plan. It is due because there were {lim['down_every_max']} weeks or more without a lighter one."
        longest = max((w["longest_km"] for k, w in done.items() if k >= add_days(monday(t), -28)), default=0)  # never more than 2 km past the longest recent run
        long_km = row.get("long_km") and min(round(row["long_km"] * (0.7 if down and not row["down"] else 1)), round(longest + 2) if longest else 99)
        if self.profile.get("goal"):  # the plan already has this week, rebuilt from what was really run
            _, _, first, r = life.rebuild(self)
            mine = next((w for w in r["weeks"] if w["week"] == week), None) if r["ok"] else None
            draft = mine["sessions"] if mine else [s for s in self.s.sessions(week, add_days(week, 6)) if s["status"] == "planned"]
            draft = [s for s in draft if s["date"] >= t]
            target, down, long_km = (round(mine["km"], 1), mine["down"], mine["long_km"]) if mine else (target, down, long_km)
            why_down = "The plan has a lighter week here." if down else None
        else:
            draft = plan.draft_week(week, target, self.phase(week), self.profile, lim, lastq, easier=bool(eo and eo["until"] >= week), down=down, long_km=long_km)
        draft = [x for s in draft if (x := self.within_hold(s))]
        six = [k for k in done if k >= add_days(monday(t), -35)]
        split = lambda w: round(100 * w["split"][0] / sum(w["split"])) if sum(w["split"]) else None
        runs = [self.run_line(r) for r in self.s.runs(add_days(t, -20))]
        this = self.s.sessions(monday(t), t)
        rec = self.recovery()
        first = next((w for w in self.s.wellness(add_days(t, -42)) if w.get("ctl")), {})
        missing = ["recovery score, not enough data on " + ", ".join(rec["missing"])] if rec["score"] is None else []
        if n := sum(done[k]["rpe_missing"] for k in six[-1:]):
            missing.append(f"RPE for {n} runs this week")
        race = self.profile.get("race")
        facts = {"today": t, "weekday": day_name(t), "phase": self.phase(), "person": self.person(), "race": race and {**race, "weeks_to_go": (D(monday(race["date"])) - D(monday(t))).days // 7}, "goals": self.profile["goals"], **({"goal": planner.goal_line(self.profile["goal"])} if self.profile.get("goal") else {}),
                 "weeks": [{"week_of": k, "finished": k < monday(t), "km": done[k]["km"], "time": hm(done[k]["minutes"]), "minutes": done[k]["minutes"], "runs": done[k]["runs"], "longest_km": done[k]["longest_km"],
                            "easy_pct": split(done[k]), "session_load": done[k]["srpe"] if not done[k]["rpe_missing"] else None} for k in six],
                 "easy_share_3_weeks_pct": calc.easy_share(done, t), "easy_band_pct": rules.easy_band(self.profile, self.phase()),
                 "load": {**self.load_now(), "fitness_6_weeks_ago": first.get("ctl") and round(first["ctl"], 1)}, "last_7_days": self.srpe(), "recovery": rec,
                 "this_week_plan": [self.brief(s) for s in this], "runs_last_3_weeks": runs, "flags": self.history_flags() + self.standing_flags(), "limits_in_force": self.in_force(), "goal_check": self.goal_check(), "life": stress,
                 "next_week": {"week_of": week, "phase": self.phase(week), "down_week": down, "why_down_week": why_down, "target_km": target, "long_run_km_in_season_plan": long_km, "compared_with": f"{base_name}: {base.get('km')} km, {hm(base.get('minutes') or 0)}",
                               "max_km": round((base.get("km") or 0) * (1 + lim["week_up_normal"] / 100), 1) or None, "max_minutes": round((base.get("minutes") or 0) * (1 + lim["week_up_normal"] / 100)) or None,
                               "available_days": self.profile["days"], "long_run_day": self.profile["long_day"], "strength_days": self.profile["strength_days"]},
                 "draft_week": [{"date": s["date"], "weekday": day_name(s["date"]), "kind": s["kind"], "title": s["title"], "minutes": s["minutes"], "km": s["km"], **(s["shape"])} for s in draft], "missing": missing}
        return facts, draft

    def run_review(self, f):
        if self.race_first():
            return
        week = self.review_week()
        facts, draft = self.review_facts(week, f.get("stress", ""))
        seen = {}

        def check(d):
            texts = [d[k] for k in ("headline", "evidence", "meaning", "next_week")]
            try:
                built = self.build_week(week, d["sessions"], draft)
            except ValueError as e:
                return str(e)
            if bad := ungrounded(texts, [facts, d["sessions"], [(s["title"], s["minutes"], s["km"], s["hr_cap"]) for s in built]]):
                return f"These numbers are not in FACTS: {', '.join(dict.fromkeys(bad))}. Use only numbers from FACTS."
            seen.update(prose=d)
            blocks = [x for x in self.check_week(week, built) if x["level"] == "block"]
            seen.update(built=built, block=blocks[0] if blocks else None)
            return f"The week breaks a limit. {blocks[0]['title']}: {blocks[0]['evidence']}" if blocks else None

        try:
            d = self.think("Looking at six weeks", prompts.REVIEW, prompts.REVIEW_TASK, facts, check)
            sessions, note = seen["built"], ""
        except BrainError as e:
            if e.kind != "invalid" or not seen.get("block"):
                self.set_flow({**f, "retry": {"text": f.get("stress", "")}})
                return self.say(f"{e.message} Your answer is saved.", kind="error", retry=True)
            d, sessions = seen["prose"], draft  # the words were fine, the week was not: use the one built from the limits
            d["next_week"] = "The first version of this week broke one of your limits, so this one is built straight from the limits."
        rid = self.s.add_note("review", {"week": week, "stress": f.get("stress"), **{k: d[k] for k in ("verdict", "headline", "evidence", "meaning", "next_week")}, "flags": facts["flags"], "weeks": facts["weeks"]})
        p = self.propose_week(week, sessions, d["next_week"], {"review": rid})
        self.set_flow(None)
        self.say(f"{d['verdict']}. {d['headline']}", kind="review", review=rid, proposal=p["id"])

    # ---------------------------------------------------------------- open chat
    def on_open(self, text, _f=None):
        if life.quick(self, text):
            return
        t = self.today
        hits = self.s.search(text)
        recent = [self.brief(s) for s in self.s.sessions(add_days(t, -4), add_days(t, -1)) if s["status"] in ("planned", "missed")]
        done = self.weeks()
        said = [m for m in self.s.messages(limit=9)[:-1] if m["role"] in ("me", "coach")]
        rec = self.recovery()
        facts = {"message": text, "person": self.person(), "today": t, "weekday": day_name(t), "phase": self.phase(), "race": self.profile["race"], "goals": self.profile["goals"], **({"goal": planner.goal_line(self.profile["goal"])} if self.profile.get("goal") else {}), "injuries": self.profile["injuries"],
                 "coming_sessions": [self.brief(s) for s in self.coming(14)], "recent_sessions": recent, "free_days": [{"date": x, "weekday": day_name(x)} for i in range(8) if (x := add_days(t, i)) not in {y["date"] for y in self.coming(8) if y["kind"] in RUN_KINDS}], "recent_runs": [self.run_line(r) for r in self.s.runs(add_days(t, -10))],
                 "weeks": [{"week_of": k, "km": w["km"], "time": hm(w["minutes"])} for k, w in list(done.items())[-6:]], "recovery": rec, "load": self.load_now(),
                 "zones_bpm": calc.zones(self.profile["lthr"]) if rules.hr_known(self.profile) else None, "easy_hr_cap": rules.hr_cap("easy", self.profile, self.limits), "flags": self.standing_flags(), "limits_in_force": self.in_force(), "goal_check": self.goal_check(),
                 "season_ahead": [{k: r[k] for k in ("week", "phase", "km", "long_km", "down")} for r in self.s.get("season", []) if r["week"] >= monday(t)],
                 "sources": [{"title": h["title"], "author": h["author"], "excerpt": h["text"]} for h in hits], "earlier_messages": [{"who": m["role"], "text": m["text"][:300]} for m in said[-6:]]}

        def check(d):
            if not d["reply"].strip():
                return "reply must have text."
            if facts["limits_in_force"] and rules.asserted(d["reply"], PUSH):
                return "It encourages training against limits_in_force. Support them."
            if bad := ungrounded([d["reply"]], facts):
                if d["covered"] == "not_a_question" or d["intent"] != "answer":
                    return f"These numbers are not in FACTS: {', '.join(dict.fromkeys(bad))}."

        d = self.think("Thinking", prompts.CHAT, prompts.CHAT_TASK, facts, check)
        if d["intent"] == "after_run":
            self.start_after_run()
            if self.flow and self.flow["kind"] == "after_run" and len(text.split()) > 4:
                self.on_after_run(text, self.flow)
            return
        if d["intent"] == "review":
            return self.start_review()
        if d["intent"] in ("missed", "change"):
            return self.changed(d, text)
        if d["intent"] in ("too_hard", "too_easy"):
            return life.feel(self, d["intent"].removeprefix("too_"))
        if d["intent"] == "new_goal":
            return self.say("That's a new goal. Let's set it up properly, so you can see the plan before anything changes. Your history stays.", kind="answer", start=text[:300])
        cites = [c for c in d["citations"] if any(h["title"] == c["source"] and feedback.norm(c["quote"]) and feedback.norm(c["quote"]) in feedback.norm(h["text"]) for h in hits)]
        note = None
        if d["covered"] != "not_a_question" and (d["covered"] == "no" or not cites):
            note = "Not from your sources. They don't cover this." if self.s.docs() else "Not from your sources. You haven't added any yet."
        elif d["covered"] == "partly":
            note = "Your sources cover only part of this."
        self.say(d["reply"], kind="answer", citations=cites, note=note)

    def changed(self, d, text):
        """Missed or changed sessions. The reason decides, and code holds the line on what each reason allows."""
        ch, why = dict(d["change"]), d["reason"]
        s = self.s.session(ch.get("session_id") or "")
        if s and ch["action"] in ("rest", "ease", "shorten") and any(f["key"] == "pain_hold" for f in self.hold_blocks([s])):  # already stopped: one ruling, not a second proposal
            p = next((p for p in self.s.proposals("pending") if p["kind"] == "pain"), None)
            return self.say(d["reply"], kind="answer", proposal=p and p["id"])
        if d["intent"] == "missed" or why in ("sick_below_neck", "pain"):
            if why == "none":
                self.set_flow({"kind": "missed", "session_id": ch.get("session_id"), "said": text})
                return self.say("What got in the way? It decides what we do.", kind="ask", chips=["Life got busy", "Too tired", "Sick", "Pain", "Too hot"])
            if why == "sick_below_neck":
                sick = [x for x in self.coming(3)]
                self.apply([{"date": x["date"], "before": x, "after": None} for x in sick], "sick")
                return self.say("No running while you have a fever, or anything in your chest, stomach or whole body. "
                                + (f"I took {' and '.join(day_name(x['date']) for x in sick)} off the plan. " if sick else "") + "Tell me when you've had a full day without symptoms, and we'll start easy.")
            if why == "pain" and self.s.get("pain_hold"):
                return self.say(self.hold_line(), kind="note")
            if why == "pain":
                self.set_flow({"kind": "pain", "session_id": ch.get("session_id")})
                return self.say("Pain changes the plan. Where is it, and is it sharp, getting worse, or changing your stride?", kind="ask")
            if why in ("tired", "sick_above_neck") and ch["action"] not in ("rest", "ease"):
                ch["action"] = "ease"
            if why == "life" and s and ch["action"] in ("none", "rest", "move"):  # move it if there's room, otherwise drop it
                to = self.room_for(s)
                if (ch["action"], ch.get("to_date")) != (("move", to) if to else ("rest", None)):
                    ch.update(action="move" if to else "rest", to_date=to)
                    d = {**d, "reply": ""}
            if why == "heat" and ch["action"] == "none" and s:
                ch.update(action="shorten", minutes=round(s["minutes"] * 0.7))
        if ch["action"] == "none":
            return self.say(d["reply"], kind="answer")
        ok, note, pid = self.change(ch, ch.get("why") or "", given=d["intent"] == "missed", asked=d["intent"] == "change")
        if ok and why == "life" and ch["action"] == "move":
            d = {**d, "reply": "If that day doesn't work either, say so and I'll drop it."}
        if not ok and d["intent"] == "missed" and ch["action"] == "move":  # no room: drop it, never squeeze it in
            ok, note2, pid = self.change({**ch, "action": "rest"}, "no room to move it", given=True)
            note = f"{note} {note2}"
        self.say(note if not ok else f"{note} {d['reply']}", kind="answer", proposal=pid)

    def on_missed(self, text, f):
        self.set_flow(None)
        why, lost, s = life.reason_in(text), life.missed_now(self), self.s.session(f.get("session_id") or "")
        if why == "sick" and not re.search(life.BELOW, text.lower()) and not re.search(r"\bcold\b|\bnose\b|\bthroat\b|\babove\b", text.lower()):
            self.set_flow({**f, "kind": "missed"})
            return self.say("Sorry to hear that. Is it only above the neck, like a runny nose, or also fever, chest, stomach or body aches?", kind="ask", chips=["Above the neck", "Fever, chest or stomach"])
        if re.search(life.BELOW + r"|\babove the neck\b", text.lower()):
            why = "sick"
        if not why or not s:
            return self.on_open(f"{f.get('said', '')} (Reason: {text})")
        reason = {"sick": "sick_below_neck" if re.search(life.BELOW, text.lower()) else "sick_above_neck"}.get(why, why)
        ahead = s["date"] >= self.today and s["status"] == "planned"
        best = max(lost, key=lambda x: (x["kind"] == "long", is_hard(x), x["minutes"]), default=s) if reason == "life" else s
        act = {"tired": "ease", "sick_above_neck": "ease"}.get(reason, "none") if ahead else "none" if reason in ("life", "pain", "sick_below_neck") else "rest"
        self.changed({"intent": "missed", "reason": reason, "reply": "", "change": {"action": act, "session_id": best["id"], "to_date": None, "minutes": None, "why": text[:120]}}, text)
        if reason in ("life", "tired", "heat", "sick_above_neck") or reason == "sick_below_neck":
            life.settle_missed(self, why, [x for x in lost if x["id"] != best["id"] or (self.s.session(best["id"]) or {}).get("status") != "planned"])

    def on_pain(self, text, f):
        """Pain reported away from a run: the same rule, on the runner's words."""
        self.set_flow(None)
        text = f"{(f or {}).get('said') or ''} {text}".strip()  # "my knee hurts", then "not sharp"
        if (h := self.s.get("pain_hold")) and h["until"] >= self.today:
            p = next((p for p in self.s.proposals("pending") if p["kind"] == "pain"), None)
            if h["where"].split()[-1] in text.lower() or not rules.find_part(text)[0]:
                return self.say(self.hold_line(), kind="proposal" if p else "note", **({"proposal": p["id"]} if p else {}))
        n = feedback.niggle(text) or feedback.niggle("pain in " + text) or {"part": None, "kind": "pain", "words": text}
        for k in rules.urgent_pain("pain " + text):
            n[k] = True
        runs = self.s.runs(add_days(self.today, -30))
        history = [{"niggles": [n]}] + [self.s.feedback(r["id"]) or {} for r in reversed(runs)]
        fl = next((x for x in rules.pain_flags(history, self.limits) if x["level"] == "act"), None)
        if fl:
            d = self.pain_rest(rules.place(n), fl, fl["key"] == "pain_urgent")
            return self.say(d["text"], kind="proposal", proposal=d["proposal"])
        s = self.next_session()
        ok, note, pid = self.change({"action": "rest", "session_id": s["id"]}, "pain") if s and s["date"] <= add_days(self.today, 1) else (True, "", None)
        self.say(f"No running on it today. {note} Tell me tomorrow morning how it feels. If it turns sharp or lasts over 30 minutes after waking, we stop for longer.", kind="answer", proposal=pid)

    # ---------------------------------------------------------------- tests, phase review, race plan
    def propose_test(self, kind, day):
        s = self.make(day, kind, note=plan.test_sessions()[kind])
        old = [x for x in self.s.sessions(day, day) if x["status"] == "planned" and x["kind"] in RUN_KINDS]
        if old and old[0]["origin"] == "runharness":
            s.update(id=old[0]["id"], event_id=old[0].get("event_id"))
        near = [x for x in self.s.sessions(add_days(day, -2), add_days(day, 2)) if x["status"] in ("planned", "done") and x["id"] not in {o["id"] for o in old}]
        blocks = self.hold_blocks([s]) + [f for f in rules.structure_flags(near + [s]) if f["level"] == "block"]
        return self.s.put_proposal({"kind": "test", "status": "blocked" if blocks else "pending", "title": f"{s['title']} on {day_name(day)}", "reason": s["note"],
                                    "changes": [{"date": day, "before": old[0] if old else None, "after": s}], "flags": blocks})

    def test_result(self, run, s):
        """A finished test turns into a zone proposal. Code reads the result; the runner approves it."""
        if not s or s["kind"] not in ("test_lt1", "test_tt"):
            return
        p, lim = self.profile, self.limits
        r = calc.lt1_test(run, lim) if s["kind"] == "test_lt1" else calc.tt_test(run)
        self.s.add_note("test", {"kind": s["kind"], "date": run["start"][:10], **r})
        if not r["ok"]:
            return self.say(f"I can't read a result from this test. {r['why']}")
        if s["kind"] == "test_tt":
            m, sec = r["threshold_pace"].split(":")
            new = {"lthr": r["lthr"], "threshold_pace_secs": int(m) * 60 + int(sec), "thresholds_from": f"30-min time trial, {run['start'][:10]}"}
            pr = self.s.put_proposal({"kind": "zones", "title": f"Threshold heart rate {p['lthr']} to {r['lthr']}", "reason": f"Your last 20 minutes averaged HR {r['lthr']}, and the 30 minutes averaged {r['threshold_pace']} per km. All zones follow from this.",
                                      "changes": [], "profile": new, "flags": [], "rows": [["Threshold HR", p["lthr"], r["lthr"]], ["Easy cap", bpm(lim["easy_cap"], p["lthr"]), bpm(lim["easy_cap"], r["lthr"])]]})
            return self.say("The time trial gives you new zones.", kind="proposal", proposal=pr["id"])
        cap, pct = bpm(lim["easy_cap"], p["lthr"]), round(100 * r["hr"] / p["lthr"])
        text = f"Heart rate drifted {r['drift_pct']}% over the 60 minutes at HR {r['hr']}, {r['pace']} per km. "
        lo, hi = rules.LIMITS["easy_cap"][1:3]
        to = pct if r["at_or_below_lt1"] and r["hr"] > cap else round(100 * (r["hr"] - 5) / p["lthr"]) if not r["at_or_below_lt1"] and r["hr"] <= cap else None
        text += "That's at or below LT1. " if r["at_or_below_lt1"] else "That's above LT1. "
        if to is None or not lo <= to <= hi:
            return self.say(text + f"Your easy cap of {cap} stays.")
        pr = self.s.put_proposal({"kind": "zones", "title": f"Easy cap {cap} to {bpm(to, p['lthr'])}", "reason": text + "One test in one kind of weather is a guide, not a law.", "changes": [], "limits": {"easy_cap": to}, "flags": [],
                                  "rows": [["Easy cap", cap, bpm(to, p["lthr"])]]})
        self.say(text, kind="proposal", proposal=pr["id"])

    def phase_review(self):
        week = add_days(monday(self.today), 7)
        facts, _ = self.review_facts(week, "")
        for k in ("draft_week", "next_week", "life"):
            facts.pop(k)
        facts["next_phase"], facts["tests"] = self.phase(add_days(self.today, 7)), self.s.notes("test")[:4]
        facts["niggles"] = [{"date": r["start"][:10], "niggles": n} for r in self.s.runs(add_days(self.today, -60)) if (n := (self.s.feedback(r["id"]) or {}).get("niggles"))]
        d = self.think("Looking back at the phase", prompts.PHASE, prompts.PHASE_TASK, facts, lambda d: self.numbers_ok(d, facts))
        self.s.add_note("phase", {"phase": self.phase(), **d})
        self.busy = None

    def race_plan(self):
        p, race = self.profile, self.profile.get("race")
        if not race:
            raise BrainError("invalid", "add a race first")
        km = race.get("km") or 42.2
        secs, goal = calc.goal_secs, self.goal_check()
        splits = {g: {"finish": t, "pace_per_km": calc.split_paces(secs(t), km), "half": hm(secs(t) / 120)} for g, t in p["goals"].items() if secs(t)}
        longs = [self.run_line(r) for r in self.s.runs(add_days(self.today, -70)) if (r.get("secs") or 0) >= 75 * 60][-5:]
        fuel = [{"date": r["start"][:10], "fueling": f} for r in self.s.runs(add_days(self.today, -70)) if (f := (self.s.feedback(r["id"]) or {}).get("fueling"))]
        lessons = [{"date": r["start"][:10], "said": x} for r in self.s.runs() if (x := (self.s.feedback(r["id"]) or {}).get("lessons")) and x != "not given"][-3:]
        facts = {"race": race, "person": self.person(), "lessons_from_earlier_races": lessons, "climate": p["climate"], "splits": splits, "goal_check": goal, "race_hr": goal["race_hr"], "hr_cap_first_half": round(sum(goal["race_hr"]) / 2), "long_runs": longs, "fueling_used": fuel, "injuries": p["injuries"],
                 "sources": [{"title": h["title"], "excerpt": h["text"]} for h in self.s.search("race fueling carbohydrate gels sodium pacing taper", 6)]}
        d = self.think("Writing your race plan", prompts.RACE, prompts.RACE_TASK, facts, lambda d: self.numbers_ok(d, facts))
        self.s.add_note("race_plan", {"splits": splits, "goal": goal["goal_supported"], **d})
        self.busy = None

    @staticmethod
    def numbers_ok(d, facts):
        bad = ungrounded([v for v in d.values() if isinstance(v, str)], facts)
        return f"These numbers are not in FACTS: {', '.join(dict.fromkeys(bad))}. Leave them out." if bad else None

    # ---------------------------------------------------------------- daily check
    def morning(self):
        """Once a day after a sync: overtraining and recovery rules, applied without waiting for a run."""
        t = self.today
        if self.s.get("checked") == t or self.s.get("hold") or self.s.get("pain_hold") or not self.profile["onboarded"]:
            return
        self.s.set("checked", t)
        for s in self.s.sessions(add_days(t, -7), add_days(t, -1)):
            if s["status"] == "planned" and s["kind"] in RUN_KINDS:
                self.s.put_session({**s, "status": "missed"})
        life.roll(self)
        o = next((f for f in self.standing_flags() if f["key"] == "overtraining"), None)
        eo = self.s.get("easy_only")
        if o and not (eo and eo["until"] > t):
            return self.say(f"{o['evidence']} {self.easy_only(o)['text']}", kind="note")
        rec, s = self.recovery(), next((x for x in self.coming(0) if is_hard(x) and x["kind"] != "race"), None)
        if rec["state"] == "easy" and s:
            d = self.auto(s, {"kind": "easy", "minutes": min(s["minutes"], 45)}, f"Your recovery score is {rec['score']:g} this morning, so today is easy instead of hard.", True)
            self.say(d["text"], kind="note")
