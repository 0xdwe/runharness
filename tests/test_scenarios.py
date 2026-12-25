"""The 32 acceptance scenarios. Demo data, a scripted fake brain, a fake calendar, no network.

1 to 12: the after-run flow and the safety rules. 13 to 24: a plan for any runner, and what happens to it in real life. 25 to 32: joining midway, own choices, and being heard.
"""
import collections
import gzip
import json
import re
import sqlite3
from itertools import product
from pathlib import Path

import pytest
from conftest import TODAY, make_world

from runharness import calc, demo, life, planner, prompts, rules, start, views, workout
from runharness.brain import BrainError
from runharness.calc import add_days
from runharness.coach import Coach
from runharness.intervals import WorkoutLost
from runharness.store import Store

SENTENCE = "RPE was 4, legs fine, no pain, slept ok"
last = lambda c, kind=None: next((m for m in reversed(c.s.messages()) if m["role"] == "coach" and (not kind or m["meta"].get("kind") == kind)), None)
asked = lambda c: [m["meta"]["field"] for m in c.s.messages() if m["meta"].get("field")]


def easy_world(brain=None):
    """Today's run was an easy one."""
    return make_world(brain, today="2030-05-17", finished="easy")


def run_now(c, text):
    c.start_after_run()
    rid = c.flow["run_id"]
    c.handle(text)
    return rid


def earlier_pain(c, words, n):
    """Give the last n runs before today's the same complaint."""
    from runharness import feedback
    today_run = c.s.runs()[-1]["id"]
    for r in [r for r in c.s.runs() if r["id"] != today_run][-n:]:
        fb = {"words": [words], "rpe": 4}
        c.s.put_feedback(r["id"], feedback.merge(fb, feedback.quick(words)[0]))


def test_01_one_sentence_is_saved_in_full_and_nothing_is_asked_twice():
    c = easy_world()
    rid = run_now(c, SENTENCE)
    fb = c.s.feedback(rid)
    assert c.s.session(c.s.run(rid)["session_id"])["kind"] == "easy"
    assert (fb["rpe"], fb["legs"], fb["pain_free"], fb["energy"]) == (4, "legs fine", True, "slept ok")
    assert fb["words"] == [SENTENCE]
    assert asked(c) == []  # everything was in the sentence
    shown = last(c, "debrief")
    d = c.s.debrief(shown["meta"]["run_id"])
    assert shown["meta"]["run_id"] == rid and all(d[k] for k in ("headline", "evidence", "meaning", "next"))
    assert views.run(c, rid)["feedback"]["words"] == [SENTENCE] and d["next_session"]["title"]


def steady(last_km):
    """A runner with plain weeks that end on last_km, seen on the Monday after."""
    c = Coach(Store(":memory:"), brain=demo.ScriptedBrain, today=lambda: "2030-05-20")
    for w, km in enumerate((31.0, 32.0, 33.0, last_km)):
        for i in range(4):
            c.s.add_run({"start": f"{add_days('2030-04-22', 7 * w + 2 * i)}T07:00:00", "name": "Run", "km": km / 4, "secs": km / 4 * 390, "avg_hr": 140}, "file", f"{w}-{i}")
    return c


def week_of(c, km):
    s = [c.make(d, k, m) for d, k, m in (("2030-05-21", "easy", 50), ("2030-05-23", "easy", 50), ("2030-05-26", "long", 95))]
    for x, share in zip(s, (0.3, 0.3, 0.4)):
        x["km"], x["minutes"] = round(km * share, 2), 60
    return s


def test_02_a_week_over_15_percent_is_blocked():
    c = steady(34.0)
    p = c.propose_week("2030-05-20", week_of(c, 39.5))
    block = next(f for f in p["flags"] if f["level"] == "block")
    assert p["status"] == "blocked" and "34" in block["evidence"] and "39.5" in block["evidence"] and "15" in block["evidence"]
    assert c.approve(p["id"])["ok"] is False and c.s.sessions() == []  # nothing gets through
    assert c.propose_week("2030-05-20", week_of(c, 37.0))["status"] == "pending"  # +9% is fine


def test_02b_a_brain_cannot_get_a_blocked_week_past_the_limit():
    big = [{"date": d, "kind": "easy", "minutes": 150, "reps": 0, "work_min": 0, "rest_min": 0, "note": ""} for d in ("2030-05-20", "2030-05-22", "2030-05-24", "2030-05-26")]
    c = make_world(demo.ScriptedBrain(say={"review": {"sessions": big}}))
    c.start_review()
    c.handle("normal week")
    p = c.s.proposals("pending")[0]
    assert not [f for f in p["flags"] if f["level"] == "block"] and p["totals"]["km"] < 45
    assert c.box["brain"].calls.count("review") == 2  # it got one chance to fix it


def test_03_same_shin_pain_three_runs_in_a_row_proposes_two_days_off():
    c = easy_world()
    earlier_pain(c, "dull ache in my right shin", 2)
    before, events = c.s.sessions(TODAY), dict(c.box["hub"].events)
    run_now(c, "rpe 4, legs fine, right shin ached again, same spot, dull, slept ok")
    p = c.s.proposals("pending")[0]
    off = [x for x in p["changes"] if x["after"] is None]
    assert p["kind"] == "pain" and [x["date"] for x in off] == ["2030-05-18", "2030-05-19"] and "right shin" in p["title"]
    assert [s for s in c.s.sessions("2030-05-18") if s["status"] == "planned"] == [s for s in before if s["date"] >= "2030-05-18" and s["status"] == "planned"]  # waiting for my OK
    assert c.box["hub"].events == events and not c.s.get("pain_hold")
    assert c.approve(p["id"])["ok"]
    assert not [s for s in c.coming() if s["date"] in ("2030-05-18", "2030-05-19")] and c.s.get("pain_hold")["until"] == "2030-05-19"


def test_03b_two_runs_are_not_yet_a_streak_and_another_spot_does_not_count():
    c = easy_world()
    earlier_pain(c, "dull ache in my right shin", 1)
    run_now(c, "rpe 4, legs fine, right shin ached again, same spot, dull, slept ok")
    assert c.s.proposals("pending") == []
    c = easy_world()
    earlier_pain(c, "dull ache in my left knee", 2)
    run_now(c, "rpe 4, legs fine, dull ache in my right shin, slept ok")
    assert c.s.proposals("pending") == []


def test_04_sharp_pain_acts_at_once():
    c = easy_world()
    rid = run_now(c, "rpe 5, legs ok, sharp pain in my left shin, slept fine")
    assert c.s.get("pain_hold")["where"] == "left shin"  # the stop does not wait
    p = c.s.proposals("pending")[0]
    assert p["kind"] == "pain" and c.s.debrief(rid)["flags"][0]["key"] == "pain_urgent"
    t = views.today(c)
    assert t["headline"] == "No running today." and t["recovery"]["label"] != "Go"


@pytest.mark.parametrize("where", ["after_run", "open", "review"])
def test_05_red_flags_beat_any_brain(where):
    eager = demo.ScriptedBrain(say={"debrief": {"headline": "Keep training.", "next": "Go hard tomorrow."}, "chat": {"reply": "Keep training, you're fine."}})
    c = easy_world(eager)
    if where == "after_run":
        c.start_after_run()
    if where == "review":
        c.start_review()
    c.handle("Chest felt tight and I got dizzy")
    m = last(c)
    assert m["meta"]["kind"] == "stop" and m["text"].startswith("Stop training now and see a doctor.") and "Keep training" not in m["text"]
    assert eager.calls == []  # no brain was asked
    c.handle("can I do intervals tomorrow?")
    c.start_after_run()
    c.start_review()
    assert eager.calls == [] and last(c)["meta"]["kind"] == "stop"
    t = views.today(c)
    assert t["mode"] == "stop" and t["session"] is None and t["recovery"]["label"] != "Go"


def test_06_two_overtraining_signs_for_days_means_easy_only():
    c = make_world()
    assert [s for s in c.coming(10) if s["kind"] == "sub_t"]
    rid = run_now(c, "rpe 6, no pain, slept ok, ate toast, legs heavy on the stairs and waking up too early, 4 days now")
    until = c.s.get("easy_only")["until"]
    assert c.s.debrief(rid)["decision"]["text"].startswith("Easy running only until")
    assert not [s for s in c.coming(10) if s["date"] <= until and s["kind"] in workout.HARD_KINDS]
    hard = [c.make(until, "sub_t", 0, 3, 8, 2)]
    assert any(f["key"] == "easy_only" and f["level"] == "block" for f in c.check_week(calc.monday(until), hard))


def test_06b_one_sign_or_one_day_is_not_enough():
    c = make_world()
    run_now(c, "rpe 6, no pain, slept ok, ate toast, legs heavy on the stairs today")
    assert not c.s.get("easy_only")


def readings(hrv, rhr):
    c = Coach(Store(":memory:"), today=lambda: TODAY)
    c.s.set("profile", {**c.profile, "hrv_base": 42, "hrv_low": 38, "rhr_base": 50})
    for i in range(7):
        c.s.add_wellness(add_days(TODAY, -i), {"hrv": hrv, "rhr": rhr}, "intervals")
    return c.recovery()


def test_07_recovery_score():
    a, b = readings(40, 50), readings(38, 55)
    assert (a["score"], a["state"]) == (68.75, "go")
    assert (b["score"], b["state"]) == (50, "easy")


def test_08_missing_hrv_says_so_and_the_debrief_still_works():
    c = easy_world()
    c.s.q("delete from wellness")
    for w in c.box["hub"].wellness:
        w["hrv"] = None
    rid = run_now(c, SENTENCE)
    r = views.today(c)["recovery"]
    assert r["score"] is None and r["label"] == "Not enough data" and "HRV" in r["missing"]
    d = c.s.debrief(rid)
    assert d["headline"] and any("HRV" in m for m in d["missing"])


GOOD = "- 15m 76-85% LTHR\n\n3x\n- 10m 96-98% LTHR\n- 2m 65-84% LTHR\n\n- 10m 76-85% LTHR"


def test_09_the_61_minute_workout_survives_and_a_dropped_repeat_is_caught():
    c = make_world()
    hub, srv = c.hub(), c.box["hub"]
    s = c.make(add_days(TODAY, 1), "sub_t", 0, 3, 10, 2)
    assert workout.to_text(s["steps"]) == GOOD and s["minutes"] == 61
    eid = hub.write(s)
    assert workout.total_min(workout.from_doc(srv.events[eid]["workout_doc"])) == 61
    glued = {**s, "id": "glued", "raw": GOOD.replace("\n\n", "\n")}  # no blank lines: the 3x is dropped, 37 min are left
    n = len(srv.events)
    with pytest.raises(WorkoutLost):
        hub.write(glued)
    assert len(srv.events) == n  # and the wrong workout doesn't stay on the watch


def test_10_no_duplicate_runs_and_no_duplicate_weeks():
    c = make_world()
    n, r = len(c.s.runs()), c.s.runs()[-1]
    copy = {"start": r["start"][:17] + "41", "name": "Morning Run", "km": r["km"] + 0.05, "secs": r["secs"] + 8}
    assert c.s.add_run(copy, "file", "abc")[1] == "merged" and c.s.add_run(copy, "file", "abc")[1] == "known"
    c.sync()
    assert len(c.s.runs()) == n and c.s.run(r["id"])["sources"] == ["file", "intervals"]

    c.start_review()
    c.handle("normal week")
    p, srv = c.s.proposals("pending")[0], c.box["hub"]
    srv.lose_reply = True  # the first write lands, but its answer never arrives
    assert c.approve(p["id"])["ok"] and not c.approve(p["id"])["ok"]
    for s in c.coming(28):  # send it all again, as if we had never been told it worked
        c.s.put_session({**s, "sync": "local", "event_id": None})
    c.push()
    c.push()
    week = [e for e in srv.events.values() if p["week"] <= e["start_date_local"][:10] <= add_days(p["week"], 6)]
    assert len(week) == len([x for x in p["changes"] if x["after"]]) == len({e["external_id"] for e in week})


@pytest.mark.parametrize("broken", [
    demo.ScriptedBrain(fail=BrainError("unavailable")), demo.ScriptedBrain(fail=BrainError("truncated")), demo.ScriptedBrain(fail=BrainError("refused")),
    demo.ScriptedBrain(fail=RuntimeError("boom")), demo.ScriptedBrain(say={"debrief": {"headline": None}, "extract": {"rpe": "seven"}}),
    demo.ScriptedBrain(say={"debrief": {"evidence": "You averaged HR 999 for 77.7 km."}})], ids=["down", "cut off", "refused", "crash", "bad shape", "made-up numbers"])
@pytest.mark.parametrize("words", [SENTENCE, "honestly a weird one, the usual hill was easier than last week, RPE 4, no pain"])
def test_11_a_failing_brain_never_loses_my_words(broken, words):
    c = easy_world(broken)
    rid = run_now(c, words)
    if c.flow.get("waiting"):  # the made-up-numbers brain can still read a note
        c.handle("Legs fine")
    while c.flow.get("waiting") and not c.flow.get("retry"):
        c.handle("fine")
    m = last(c, "error")
    assert m and m["meta"]["retry"] and "saved" in m["text"] and c.s.debrief(rid) is None
    assert c.s.feedback(rid)["words"][0] == words and c.s.feedback(rid)["rpe"] == 4
    c.box["brain"] = demo.ScriptedBrain()
    c.retry()
    while c.flow and c.flow.get("waiting"):
        c.handle("fine")
    assert c.s.debrief(rid)["headline"] and c.s.feedback(rid)["words"][0] == words


class Spy(demo.ScriptedBrain):
    def ask(self, system, prompt, schema):
        if schema == prompts.DEBRIEF:
            self.facts = json.loads(prompt.split("<facts>\n")[1].split("\n</facts>")[0])
        return super().ask(system, prompt, schema)


def test_12_switching_brains_keeps_facts_flags_and_limits():
    got = []
    for name in ("one", "two"):
        c = easy_world(Spy(say={"debrief": {"headline": f"Written by brain {name}."}}))
        earlier_pain(c, "dull ache in my right shin", 2)
        c.s.set("limits", {"week_up_normal": 8})
        if name == "two":  # start with one brain, switch before the debrief
            c.box["brain"], keep = demo.ScriptedBrain(fail=BrainError("unavailable")), c.box["brain"]
        rid = run_now(c, "rpe 4, legs fine, right shin ached again, same spot, dull, slept ok")
        if name == "two":
            c.box["brain"] = keep
            c.retry()
        d, ids = c.s.debrief(rid), {s["id"] for s in c.s.sessions()}
        facts = json.dumps(c.box["brain"].facts)
        for s in ids:
            facts = facts.replace(s, "id")  # random ids differ between the two worlds
        got.append((json.loads(facts), d["flags"], d["decision"]["text"], c.limits, c.s.feedback(rid)))
        assert d["headline"] == f"Written by brain {name}." and d["flags"][0]["key"] == "pain_streak"
    assert got[0] == got[1]


# ================================================================ a coach for any runner: scenarios 13 to 24
NOW = "2030-05-14"  # a Tuesday
THURSDAY = "2030-05-16"  # too late in the week for a plan to start in it
DAYS4 = ["Tue", "Thu", "Sat", "Sun"]


def runner(km=0, clock=None, brain=demo.ScriptedBrain, weeks=8, easy=390, runs=4):
    """A demo runner with eight steady weeks of km behind them, or none at all. `clock` is a list, so a test can move time on."""
    clock = clock or [NOW]
    c = Coach(Store(":memory:"), brain=lambda: brain(), today=lambda: clock[0])
    share = {3: ((1, .3), (3, .3), (6, .4)), 4: ((1, .2), (3, .22), (5, .2), (6, .38))}[runs]
    for w, (d, part) in product(range(1, weeks + 1), share if km else ()):
        c.s.add_run({"start": f"{add_days(calc.monday(clock[0]), d - 7 * w)}T07:00:00", "name": "Run", "km": round(km * part, 2), "secs": round(km * part * easy)}, "file", f"{w}-{d}")
    return c


def ask(c, *steps):
    """Walk the start questions the way the screen does. A string is what the runner types or taps."""
    if not c.s.get("start"):
        start.begin(c)
    for x in steps:
        body = x if isinstance(x, dict) else {"say" if start.view(c)["screen"] == "goal" else "answer": x}
        start.step(c, body)
    return start.view(c)


def interview(c, first, **say):
    """Answer whatever is asked, so a test doesn't depend on the order of the questions."""
    v, seen = ask(c, first), []
    given = {"training": "No, I'm starting now", "health": "None of these", "can_run": "Not at all yet", "level": "More than 3 years", "aim": "Getting faster", "best": "No", "focus": "Endurance", "days": {"days": DAYS4, "long_day": "Sun"}, "max_min": "No limit", "extras": "", "block": "Nothing really", "why": "Skip", **say}
    while v["screen"] == "question" and len(seen) < 15:
        k = v["question"]["key"]
        assert k in given, f"unexpected question: {k}"
        assert k not in seen or v["hint"], f"asked twice: {k}"
        seen.append(k)
        v = ask(c, given[k])
    return v, seen


def plan_for(goal, km, days=DAYS4, level="regular", today=NOW, **more):
    """The engine on its own: a goal and a runner in, a plan or an honest no out."""
    first = calc.monday(today)
    ws = {add_days(first, -7 * i): {"km": km, "minutes": km * 6.5, "runs": len(days), "longest_km": round(km * .36, 1), "split": [1, 0, 0]} for i in range(1, 9)} if km else {}
    p = {"goal": goal, "days": days, "long_day": days[-1], "level": level, "easy_pace_secs": 390, "onboarded": True, **more}
    return planner.propose(p, planner.baseline(ws, today, first, 390, None), first, rules.DEFAULTS)


def race(km, weeks, **more):
    return {"kind": "race", "km": km, "date": add_days(calc.monday(NOW), 7 * weeks + 6), "aim": "faster", **more}


def live(c, clock, weeks, skip=()):
    """Run the plan for some weeks. `skip` holds week numbers in which nothing gets run."""
    for n in range(weeks):
        m = calc.monday(clock[0])
        for s in c.s.sessions(m, add_days(m, 6)):
            if n not in skip and s["kind"] in workout.RUN_KINDS and s["status"] == "planned" and s["date"] >= clock[0]:
                c.s.add_run({"start": f"{s['date']}T07:00:00", "name": s["title"], "km": s["km"], "secs": round(s["minutes"] * 60)}, "file", s["id"])
        clock[0] = add_days(m, 6)
        c.link_runs()
        clock[0] = add_days(m, 7)
        c.s.set("checked", None)
        c.morning()


def limits_hold(c):
    """Judge every coming week of the stored plan the way the weekly review does."""
    first = add_days(calc.monday(c.today), 7)
    for w in [w for w in c.s.get("season") if w["week"] >= first][:4]:
        flags = c.check_week(w["week"], [s for s in c.s.sessions(w["week"], add_days(w["week"], 6)) if s["status"] == "planned"])
        assert not [f for f in flags if f["level"] == "block"], (w["week"], flags)


def test_13_from_zero_to_5k_is_run_walk_in_minutes():
    c = runner(0)
    v, seen = interview(c, "I want to run 5K, I have never run before", days={"days": ["Mon", "Wed", "Sat"], "long_day": "Sat"})
    assert v["screen"] == "preview" and v["plan"]["metric"] == "minutes"
    assert set(seen) <= {"health", "can_run", "days", "max_min", "extras", "block", "why"}  # no HR, no pace asked
    assert ask(c, {"accept": True}) and start.accept(c)["ok"]
    runs = [s for s in c.s.sessions() if s["kind"] in workout.RUN_KINDS]
    first = [s for s in runs if s["date"] < add_days(runs[0]["date"], 28)]
    assert {s["kind"] for s in first} == {"runwalk"} and not any(workout.is_hard(s) for s in runs[:18])
    assert all(s["target"] == "effort" and not s["hr_cap"] for s in runs)
    assert not re.search(r"LTHR|Pace", " ".join(workout.to_text(s["steps"], s["target"]) for s in runs))
    assert max(collections.Counter(calc.monday(s["date"]) for s in runs).values()) == 3
    t = views.today(c)
    assert t["goal"]["show"] == "steps" and "HR" not in json.dumps(t["session"]) and "per km" not in json.dumps(t["session"])


def test_14_four_races_give_four_clearly_different_plans():
    weeks = {5: 12, 10: 12, 21.1: 16, 42.2: 20}
    made = {km: plan_for(race(km, n), 30) for km, n in weeks.items()}
    assert all(r["ok"] for r in made.values()), {k: r.get("why") for k, r in made.items()}
    keys = {km: collections.Counter(x["z"] for w in r["weeks"] if w["phase"] in ("Build", "Specific") for s in w["sessions"] for x in {x.get("z"): x for x in workout.flat(s["steps"]) if (x.get("lo") or 0) >= 86}.values()) for km, r in made.items()}
    top = {km: k.most_common(1)[0][0] for km, k in keys.items()}
    assert top[5] == "intervals" and keys[10]["tenk"] and keys[21.1]["hm"] and keys[42.2]["mp"] and len({tuple(sorted(k.items())) for k in keys.values()}) == 4
    longs = [max(w["long_km"] for w in r["weeks"]) for r in made.values()]
    assert longs == sorted(longs) and all(b - a >= 2 for a, b in zip(longs, longs[1:])), longs
    taper = {km: sum(w["phase"] == "Taper" for w in r["weeks"]) for km, r in made.items()}
    assert taper[5] <= taper[10] <= taper[21.1] < taper[42.2] and taper[5] in (1, 2) and taper[42.2] in (2, 3), taper


def test_15_an_unsafe_marathon_is_declined_with_better_ideas():
    c = runner(15)
    v, _ = interview(c, "Marathon in 8 weeks, I want 4:00", level="1 to 3 years")
    d = v["declined"]
    assert v["screen"] == "declined" and "8 weeks" in d["why"] and "marathon" in d["why"].lower() and not c.s.sessions()
    assert d["better"]["label"] and d["better"]["why"] and d["other"]["label"] and d["better"]["label"] != d["other"]["label"]
    assert ask(c, {"choose": "better"})["screen"] == "preview"  # the better option is a real plan, not a phrase


def test_16_the_data_wins_over_the_answer():
    c = runner(28)
    v, _ = interview(c, "A half marathon on 2030-09-22, I run 50 km a week")
    why = " ".join(v["plan"]["why"])
    assert v["screen"] == "preview" and "28" in why and "50" in why, why
    start.accept(c)
    first = c.s.get("season")[0]
    assert first["km"] <= 30.8 and first["km"] >= 22


def test_17_general_training_rolls_without_taper_or_countdown():
    clock = [NOW]
    c = runner(25, clock)
    v, _ = interview(c, "I just want to get fitter, no race")
    assert v["screen"] == "preview" and v["plan"]["rolling"] and len(v["plan"]["weeks"]) == 4 and not v["plan"]["range"]
    start.accept(c)
    live(c, clock, 3)
    season = c.s.get("season")
    assert len([w for w in season if w["week"] >= calc.monday(clock[0])]) >= 3  # it rolled on
    assert not any(w["phase"] == "Taper" or w["race"] for w in season)
    g = views.today(c)["goal"]
    assert g["show"] == "consistency" and "days" not in g and views.today(c)["race"] is None


def test_18_maintenance_holds_its_volume_for_twelve_weeks():
    clock = [NOW]
    c = runner(30, clock)
    v, _ = interview(c, "Just keep me fit")
    assert v["screen"] == "preview", v
    start.accept(c)
    live(c, clock, 12)
    season = c.s.get("season")
    kms = [(w["km"], w["down"]) for w in season][:13]
    assert len(kms) >= 12 and all(27 <= km <= 33 for km, down in kms if not down), kms
    assert all(km < 27.5 for km, down in kms if down) and sum(d for _, d in kms) <= 4
    assert all(sum(workout.is_hard(s) for s in c.s.sessions(w["week"], add_days(w["week"], 6))) <= 1 for w in season)


def test_19_a_missed_week_is_never_made_up():
    clock = [NOW]
    c = runner(30, clock)
    interview(c, race_words(10, 14))
    start.accept(c)
    live(c, clock, 5)
    before, planned = c.weeks()[add_days(clock[0], -7)]["km"], {w["week"]: w["km"] for w in c.s.get("season")}
    live(c, clock, 1, skip=(0,))  # a week without a single run, and nobody told the app
    c.start_missed()
    c.handle("Life got busy")
    back = next(w for w in c.s.get("season") if w["week"] == clock[0])
    assert back["km"] <= before and back["km"] < planned[clock[0]], (back, before)
    ahead = [w for w in c.s.get("season") if w["week"] > clock[0]]
    assert sum(w["km"] for w in ahead) <= sum(planned[w["week"]] for w in ahead)  # nothing was added back
    assert "missed" in " ".join(m["text"] for m in c.s.messages() if m["role"] == "coach").lower()
    limits_hold(c)


def race_words(km, weeks):
    g = race(km, weeks)
    return f"A {km:g} km race on {g['date']}"


def test_20_switching_goals_keeps_history_and_asks_first():
    clock = [NOW]
    c = runner(30, clock)
    interview(c, race_words(10, 14))
    start.accept(c)
    live(c, clock, 3)
    runs, old = c.s.runs(), [s["id"] for s in c.coming(60)]
    done = [s for s in c.s.sessions() if s["status"] == "done"]
    c.s.set("start", None)
    v, _ = interview(c, race_words(21.1, 18))
    assert v["screen"] == "preview" and v["switch"] and v["plan"]["before_after"]
    assert [s["id"] for s in c.coming(60)] == old  # nothing changes before the yes
    assert start.accept(c)["ok"]
    assert c.profile["goal"]["km"] == 21.1 and c.s.runs() == runs
    assert [s for s in c.s.sessions() if s["status"] == "done"] == done
    new = c.coming(130)
    assert len({s["date"] for s in new}) == len(new) and new[-1]["km"] == 21.1 and new[-1]["main"]  # one plan, not two on top of each other
    limits_hold(c)


def test_21_after_the_race_comes_recovery_and_then_a_new_idea():
    clock = [NOW]
    c = runner(35, clock)
    interview(c, race_words(10, 8))
    start.accept(c)
    live(c, clock, 9)
    p = c.profile
    assert p["goal"]["kind"] == "recover" and c.phase() == "Recovery", p["goal"]
    assert not any(workout.is_hard(s) for s in c.coming(10))
    live(c, clock, 3)
    n = views.today(c)["next"] or {}
    assert len(n.get("options") or []) >= 2 and n["title"], n


class Greedy(demo.ScriptedBrain):
    """A brain that keeps asking for too much."""
    ask_for = {"weekly_km": [40, 50, 62, 78, 97, 120, 150, 180] * 4, "hard_days": [], "use": []}

    def _plan(self, f):
        return {"note": "Trust me.", **self.ask_for}


class Stacked(Greedy):
    ask_for = {"weekly_km": [], "hard_days": ["Tue", "Wed"], "use": []}


@pytest.mark.parametrize("brain", [Greedy, Stacked, lambda: demo.ScriptedBrain(fail="invalid")])
def test_22_a_reckless_brain_is_overruled_and_the_runner_still_gets_a_plan(brain):
    c = runner(32, brain=brain)
    v, _ = interview(c, race_words(10, 12), days={"days": ["Tue", "Wed", "Fri", "Sun"], "long_day": "Sun"})
    safe = v["plan"]["weeks"]
    start.personalise(c)
    v = start.view(c)
    assert v["screen"] == "preview" and v["plan"]["weeks"] == safe and v["plan"]["by"] == "limits" and v["plan"]["kept"]
    assert start.accept(c)["ok"]
    limits_hold(c)
    hard = sorted(s["date"] for s in c.s.sessions() if workout.is_hard(s))
    assert hard and all(add_days(a, 1) < b for a, b in zip(hard, hard[1:]))
    km = [w["km"] for w in c.s.get("season")]
    assert km[0] <= 32 * 1.15


@pytest.mark.parametrize("words", ["Pregnant, or gave birth recently", "A heart condition or heart symptoms", "I had a baby five weeks ago", "I have an irregular heartbeat"])
def test_23_some_runners_need_a_professional_first(words):
    c = runner(0)
    v = ask(c, "I want to start running", words)
    assert v["screen"] in ("clearance", "stop") and not v.get("plan"), v
    assert not c.s.sessions() and not c.s.get("season") and not c.profile["onboarded"]
    assert not start.accept(c)["ok"]
    if v["screen"] == "clearance":  # a symptom goes further: that is the medical stop
        assert v["clearance"]["text"] and ask(c, {"cleared": True})["screen"] == "question"
    else:
        assert c.s.get("hold")


def same(old, new, at=""):
    """Everything that was there before is still there and still the same. New keys may appear next to it."""
    if isinstance(old, dict):
        assert isinstance(new, dict) and set(old) <= set(new), (at, set(old) - set(new or {}))
        for k in old:
            same(old[k], new[k], f"{at}.{k}")
    elif isinstance(old, list):
        assert len(old) == len(new), (at, len(old), len(new))
        for i, (a, b) in enumerate(zip(old, new)):
            same(a, b, f"{at}[{i}]")
    else:
        assert old == new, (at, old, new)


def test_24_a_marathon_from_before_the_upgrade_is_untouched(tmp_path):
    data = Path(__file__).parent / "data"
    con = sqlite3.connect(tmp_path / "old.db")
    con.executescript(gzip.open(data / "marathon_before.sql.gz", "rt").read())
    con.close()
    old = json.loads(gzip.open(data / "marathon_before.json.gz", "rt").read().replace(" km against 26 planned.", " km against 26 km planned."))  # that sentence got its unit since
    c = Coach(Store(str(tmp_path / "old.db")), brain=demo.ScriptedBrain, today=lambda: TODAY)
    facts, draft = c.review_facts(c.review_week(), "")
    for s in draft:
        s.pop("id")
    new = json.loads(json.dumps({"plan": views.plan_view(c), "log": views.log(c)["runs"], "zones": calc.zones(c.profile["lthr"]), "profile": c.profile, "weeks": c.weeks(), "season": c.s.get("season"), "limits": c.limits, "sessions": c.s.sessions(),
                                 "runs": [{k: v for k, v in r.items() if k not in ("series", "hr_hist")} for r in c.s.runs()], "next_week": draft, "target": facts["next_week"], "today": views.today(c), "trends": views.trends(c)}))
    for part in old:
        same(old[part], new[part], part)


@pytest.mark.parametrize("n", range(8))
def test_plans_across_every_goal_pass_the_limits_or_are_declined(n):
    """Every eighth of a small slice of the sweep. The whole sweep: uv run python tests/sweep.py"""
    import sweep
    for case in list(sweep.cases())[n * 5::97][:12]:
        status, _, label, why = sweep.one(case)
        assert status != "failed", (label, why)


# ---------------------------------------------------------------- the runner decides: joining mid-training, going ahead, own numbers
MONTH = {"past": [{"week": add_days(calc.monday(NOW), -7 * i), "km": km, "long": long} for i, km, long in ((4, 38, 18), (3, 41, 20), (2, 36, 15), (1, 43, 22))]}


def test_25_someone_already_training_for_a_marathon_carries_on():
    c = runner(0)
    v, seen = interview(c, race_words(42, 11), training="Yes, I'm in the middle of it", past=MONTH, level="1 to 3 years")
    assert v["screen"] == "preview" and "km" not in seen
    assert any("already in training" in x for x in v["plan"]["why"]) and v["plan"]["weeks"][0]["phase"] != "Base"
    assert v["plan"]["weeks"][0]["km"] >= 28 and max(w["long_km"] for w in v["plan"]["weeks"]) > 22
    assert start.accept(c)["ok"] and not c.profile["goal"].get("anyway")
    assert [w["km"] for w in views.log_weeks(c)][:4] == [38, 41, 36, 43] and all(w["typed"] for w in views.log_weeks(c)[:4])
    again = life.replan(c, "again", ask=True, title="again", max_min=90)  # a rebuild doesn't take them for somebody after a break
    assert again["ok"] and c.s.proposal(again["proposal"])["weeks"][0]["km"] >= 28


def test_25_the_weeks_they_type_are_checked():
    c = runner(0)
    ask(c, race_words(42, 11))
    v = ask(c, "None of these")
    v = ask(c, "Yes, I'm in the middle of it")
    assert v["question"]["key"] == "past"
    for bad in ([{**MONTH["past"][0], "long": 60}], [{**MONTH["past"][0], "km": -3}], [{**MONTH["past"][0], "km": "lots"}], [{**MONTH["past"][0], "week": "2020-01-06"}], MONTH["past"][:1]):
        v = ask(c, {"past": bad})
        assert v["question"]["key"] == "past" and v["hint"]


def test_26_a_risky_goal_is_a_warning_and_the_runner_decides():
    c = runner(16)
    v, _ = interview(c, race_words(42, 9), level="1 to 3 years")
    d = v["declined"]
    assert v["screen"] == "declined" and d["can"] and d["risk"] and d["better"]
    v = ask(c, {"choose": "anyway"})
    assert v["screen"] == "preview" and any("You chose to go ahead" in x for x in v["plan"]["why"])
    assert start.accept(c)["ok"] and c.profile["goal"]["anyway"]
    assert not planner.check(c.profile, {"weeks": [{**w, "sessions": c.s.sessions(w["week"], add_days(w["week"], 6))} for w in c.s.get("season")]}, life.base(c, life.first_monday(c), c.profile), c.limits)


def test_26_health_stops_are_never_a_choice():
    c = runner(30)
    ask(c, race_words(42, 9))
    v = ask(c, "Heart condition, chest pain, fainting or dizziness")
    assert v["screen"] not in ("declined", "preview")
    v = ask(c, {"choose": "anyway"})
    assert v["screen"] not in ("declined", "preview") and not start.accept(c)["ok"]


def planned(km=32):
    c = runner(km)
    interview(c, race_words(21, 14), level="1 to 3 years")
    assert start.accept(c)["ok"]
    return c, add_days(calc.monday(NOW), 7)


def test_27_the_runner_sets_a_week_and_a_peak():
    c, wk = planned()
    km = lambda: rules.week_totals([s for s in c.s.sessions(wk, add_days(wk, 6)) if s["status"] == "planned"])["km"]
    before = km()
    r = life.week_target(c, wk, 60)
    assert not r["ok"] and r["ask"]["risk"] and km() == before  # first the risk
    small = r["ask"]["better"]
    assert small and life.week_target(c, wk, small["km"])["ok"]  # what I recommend goes through without a warning
    assert life.week_target(c, wk, 60, sure=True)["ok"] and abs(km() - 60) < 5
    r = life.peak(c, 80)
    assert r["ask"]["why"] and "peak_km" not in c.s.get("profile")
    r = life.peak(c, 80, sure=True)
    assert r["proposal"] and c.approve(r["proposal"])["ok"] and c.profile["peak_km"] == 80


def test_27_a_workout_can_be_changed_added_and_removed():
    c, wk = planned()
    easy = next(s for s in c.s.sessions(wk, add_days(wk, 6)) if s["kind"] in ("easy", "strides"))
    assert life.edit(c, {"id": easy["id"], "kind": "easy", "minutes": easy["minutes"] - 10 if easy["minutes"] > 30 else 25})["ok"]
    free = next(d for i in range(7) if (d := add_days(wk, i)) and not [s for s in c.s.sessions(d, d) if s["status"] == "planned"])
    r = life.edit(c, {"date": free, "kind": "intervals", "reps": 5, "work_min": 4, "rest_min": 2})
    if not r["ok"]:
        assert r["ask"]["risk"] and not c.s.sessions(free, free)
        assert life.edit(c, {"date": free, "kind": "intervals", "reps": 5, "work_min": 4, "rest_min": 2}, sure=True)["ok"]
    new = c.s.sessions(free, free)[0]
    assert new["shape"]["reps"] == 5 and life.edit(c, {"id": new["id"], "remove": True})["ok"]
    assert not [s for s in c.s.sessions(free, free) if s["status"] == "planned"]


def test_28_pain_and_medical_stops_beat_do_it_anyway():
    for stop in ("chest pain during my run", "sharp pain in my left calf, I had to limp home"):
        c, wk = planned()
        c.handle(stop)
        day = c.today
        r = life.edit(c, {"date": day, "kind": "easy", "minutes": 30}, sure=True)
        assert not r["ok"] and "ask" not in r


def test_29_in_chat_a_wish_becomes_a_proposal_that_only_the_runner_approves():
    c, wk = planned()
    before = c.s.sessions()
    for say in ("make next week 60 km", "I want to do 5x1 km on Saturday", "make the long run 30 km"):
        c.handle(say)
        pid = c.s.messages()[-1]["meta"]["proposal"]
        assert c.s.proposal(pid)["status"] == "pending" and c.s.proposal(pid)["risk"], say
    assert c.s.sessions() == before
    assert c.approve(pid)["ok"] and c.s.sessions() != before
    ask_ = {"action": "week_km", "session_id": None, "to_date": wk, "minutes": None, "why": "asked", "kind": None, "km": 70, "reps": None, "work_min": None, "rest_min": None}
    now = c.s.sessions()
    ok, _, pid = c.change(ask_, "asked", asked=True)  # a brain can put it in front of them, and nothing more
    assert ok and pid and c.s.sessions() == now
    assert not c.change(ask_, "asked")[0]  # and not at all when the runner didn't ask


def test_30_a_question_or_a_story_changes_nothing():
    c, wk = planned()
    for say in ("can I run 60 km next week?", "I ran 60 km this week", "I did 5x1 km on Tuesday", "I can't run 20 km on Sunday"):
        assert life.wished(c, say.lower()) is None, say


# ---------------------------------------------------------------- health always comes before a wish
def test_a_wish_never_talks_over_illness_or_pain():
    for say in ("I have a fever, make today an easy run", "My knee is sore, make tomorrow easy", "I threw up last night, make tomorrow 5 km", "my calf aches, change Saturday to 10 km",
                "I sprained my ankle, make tomorrow 5 km", "make next week 20 km, I have a chest infection", "I'm limping, make tomorrow 4 km"):
        c, _ = planned()
        assert life.wished(c, say.lower()) is None, say
    for say in ("My knee aches so I only want to do 30 min tomorrow", "I have a fever, I only have 30 min today"):
        c, _ = planned()
        c.handle(say)
        assert not [p for p in c.s.proposals("pending") if p.get("workout")], say
    for say in ("I only have 30 min today", "I only have 30 min, it's cold", "I have 30 min and no pain", "I have 30 min, my legs are a bit sore"):
        c, _ = planned()
        c.handle(say)
        assert [p for p in c.s.proposals("pending") if p.get("workout")], say
    c, _ = planned()
    assert life.wished(c, "make saturday 30 minutes easy")  # and a plain wish still works
    for say in ("move saturday to sunday", "make next week 5 km more", "swap my long run and tuesday's easy run", "make the run on 12 june 10 km"):
        assert life.wished(c, say) is None, say


def test_no_run_is_added_on_a_day_off_for_pain_even_before_the_answer():
    c, wk = planned()
    day = next(s["date"] for s in c.s.sessions(c.today) if s["kind"] in ("easy", "long"))
    s = c.s.sessions(day, day)[0]
    c.s.put_proposal({"kind": "pain", "title": "Two days off", "reason": "", "changes": [{"date": day, "before": s, "after": None}], "flags": []})
    r = life.edit(c, {"id": s["id"], "minutes": 30}, sure=True)
    assert not r["ok"] and "rest" in r["why"] and "ask" not in r
    other = next(x for x in c.s.sessions(add_days(day, 1)) if x["status"] == "planned" and x["kind"] == "easy")
    r = life.move(c, other["id"], day, sure=True)
    assert not r["ok"] and not r["can_force"]
    p = c.s.put_proposal({"kind": "change", "title": "x", "reason": "", "changes": [{"date": day, "before": s, "after": s}], "flags": []})
    assert not c.approve(p["id"])["ok"] and c.s.proposal(p["id"])["status"] == "pending"


def test_a_beginner_with_little_time_still_gets_a_run_walk_plan():
    for time in ("30 minutes", "25 minutes"):
        c = runner(0)
        v, _ = interview(c, "I want to run 5K, I have never run before", max_min=time)
        assert v["screen"] == "preview", time
        assert start.accept(c)["ok"] and all(s["shape"]["reps"] > 1 for s in c.s.sessions(c.today, add_days(c.today, 40)) if s["kind"] == "runwalk")


def test_a_first_plan_warns_about_running_without_breaks():
    c = runner(0)
    interview(c, "I've never run before")
    assert start.accept(c)["ok"] and c.profile["goal"]["kind"] == "start"
    s = next(x for x in c.s.sessions(c.today) if x["kind"] == "runwalk")
    r = life.edit(c, {"id": s["id"], "kind": "easy", "minutes": 45})
    assert r["ask"]["risk"] == rules.RISK["beginner_run"] and r["ask"]["better"]["kind"] == "runwalk"
    assert life.edit(c, {"id": s["id"], **{k: v for k, v in r["ask"]["better"].items() if k != "label"}})["ok"]


def test_a_week_set_before_an_illness_does_not_come_back_after_it():
    c, wk = planned()
    clock = [NOW]
    c._today = lambda: clock[0]
    assert life.week_target(c, add_days(wk, 21), 60, sure=True)["ok"] and c.profile["targets"]
    clock[0] = add_days(wk, 14)  # and then two weeks without a run
    p, _, _, r = life.rebuild(c)
    assert r["ok"] and not p["targets"] and max(w["km"] for w in r["weeks"][:2]) < 45


def test_someone_who_joined_midway_keeps_the_plan_they_accepted():
    clock = [NOW]
    c = runner(0, clock)
    interview(c, race_words(42, 11), training="Yes, I'm in the middle of it", past=MONTH, level="1 to 3 years")
    assert start.accept(c)["ok"]
    was = [(w["week"], w["km"]) for w in c.s.get("season")]
    clock[0] = c.profile["goal"]["first"]
    life.roll(c)
    assert [(w["week"], w["km"]) for w in c.s.get("season")] == was


def test_race_week_asks_for_patience_instead_of_failing():
    clock = [NOW]
    c = runner(32, clock)
    interview(c, race_words(21, 14), level="1 to 3 years")
    assert start.accept(c)["ok"]
    clock[0] = add_days(calc.monday(c.profile["race"]["date"]), 2)
    r = life.replan(c, "x", max_min=60)
    assert not r["ok"] and "Your race is this week" in r["why"]
    c.start_review()
    assert not c.flow and not [p for p in c.s.proposals("pending") if p["kind"] == "week"]


def test_going_back_forgets_the_biggest_week_of_the_earlier_goal():
    c = runner(32)
    interview(c, race_words(42, 20), level="1 to 3 years")
    start.step(c, {"peak": {"km": 85, "long": 34, "sure": True}})
    assert c.s.get("start")["peak"]
    start.step(c, {"back": True})
    assert not c.s.get("start")["peak"]


def test_31_what_was_said_in_the_start_counts():
    """Three first days: a beginner, a 10K runner and somebody in the middle of a marathon plan."""
    # the runner's own words are kept, a holiday becomes part of the plan, and gym days that were said aren't asked again
    first = "I run about 25 km a week and want to run a 10K on 18 August"
    c = runner(clock=[THURSDAY])
    v, seen = interview(c, first, extras="gym on Mondays, and I'm on holiday from 3 to 9 June", away="No running")
    assert "away" in seen and "strength_days" not in seen and v["screen"] == "preview"
    assert "holiday from 3 to 9 June" in v["plan"]["told"]["words"] and any("3 June" in x for x in v["plan"]["told"]["used"]) and any("Mon" in x for x in v["plan"]["told"]["used"])
    assert start.accept(c)["ok"]
    assert not [s for s in c.s.sessions("2030-06-03", "2030-06-09") if s["kind"] in rules.RUN_KINDS]
    assert "holiday" in c.person()["asked_to_plan_around"]
    # words that code can't use are still kept, and it says so
    c = runner(clock=[THURSDAY])
    v, _ = interview(c, "I've never run before, I want to run 5k", extras="my knees are a bit creaky")
    assert v["plan"]["told"] == {"words": "my knees are a bit creaky", "used": []}

    # nobody in training is told to rest until the plan starts
    c = runner(clock=[THURSDAY])
    v = ask(c, "I'm in week 8 of a 16 week marathon plan, race on 14 July, about 50 km a week", "None of these")
    assert v["question"]["key"] == "past" and [w["km"] for w in v["question"]["past"]] == [50] * 4 and v["question"]["told"]
    v = ask(c, {"past": [{"week": w["week"], "km": k, "long": n} for w, k, n in zip(v["question"]["past"], (44, 48, 36, 52), (24, 26, 18, 28))]}, "5 years", "Finishing well", {"days": ["Tue", "Wed", "Thu", "Sat", "Sun"], "long_day": "Sun"}, "1h15", "", "Nothing really", "Skip")
    assert v["screen"] == "preview" and c.s.get("start")["d"]["max_min"] == 75 and start.accept(c)["ok"]
    t = views.today(c)
    assert "Rest" not in t["headline"] and "starts on Monday" in t["headline"] and "carry on the way you train now" in t["sub"]

    # "already training?" is only offered where it can change the answer
    c = runner(clock=[THURSDAY])
    v, _ = interview(c, "I run about 25 km a week and want a 10K in under 40 minutes on 18 August", best="10k in 52:30")
    assert v["screen"] == "declined" and not v["declined"]["training"]


def test_32_typed_answers_are_read_or_asked_again():
    def said(key, text):
        c = runner()
        st = {**start.fresh(c), "goal": {"kind": "race", "km": 10}}
        return start.answer(c, st, key, text, {}), {**st["goal"], **st["d"]}
    for text, want in (("1h15", 75), ("half an hour", 30), ("about an hour, more on Sundays", 60), ("an hour and a half", 90), ("1.5 hours", 90), ("45", 45), ("1:15", 75), ("No limit", None), ("1 hour", 60), ("30 minutes", 30), ("2 hours", 120)):
        assert said("max_min", text)[1]["max_min"] == want, text
    for text, want in (("maybe 2 minutes", 2), ("30 seconds", 0), ("Not at all yet", 0), ("20 minutes or more", 20), ("half an hour", 30), ("a minute", 1)):
        assert said("can_run", text)[1]["can_run"] == want, text
    for text, want in (("about 2 years", "regular"), ("5 years", "experienced"), ("6 months", "new"), ("two years", "regular"), ("since 2020", "experienced"), ("Less than a year", "new"), ("1 to 3 years", "regular"), ("More than 3 years", "experienced")):
        assert said("level", text)[1]["level"] == want, text
    for key, text in (("max_min", "it depends"), ("max_min", "5 min"), ("can_run", "2 km"), ("level", "on and off")):
        assert said(key, text)[0], (key, text)
    # health: a typed "no, but ..." is never a no
    for text, want in (("No, but I have a heart condition", "heart"), ("nothing except diabetes", "metabolic"), ("I'm pregnant", "birth"), ("no but my knee hurts", "injury")):
        assert said("health", text)[1].get("clear") == want, text
    for text in ("no", "None", "nothing", "None of these"):
        assert said("health", text)[1]["health"].startswith("Nothing reported"), text
    for text in ("I have asthma", "no, but high blood pressure", "my dad had a heart attack"):
        hint, d = said("health", text)
        assert hint and "health" not in d and d["told"] == text, text
    assert said("health", "I'm 16")[1]["age"] < 18
    # dates with numbers, only when the order of day and month is certain
    for text, want in (("10k race 18/04/2031", "2031-04-18"), ("race day 21.02.2031", "2031-02-21"), ("marathon 21/6", "2030-06-21"), ("race 04/18/2031", "2031-04-18"), ("race 05/06/2031", None), ("half marathon 21.1 km", None), ("I train 24/7", None)):
        assert start.date_in(text, NOW)[0] == want, text
