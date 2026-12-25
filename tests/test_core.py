"""What the scenarios don't reach: connections, files, permissions, onboarding, missed sessions. All fakes, no network."""
import asyncio
import json
import time

import pytest
from conftest import TODAY, make_world
from mcp.server import MCPServer
from starlette.testclient import TestClient

from runharness import brain, calc, coros, demo, feedback, importer, life, plan, rules, start, views
from runharness.app import create
from runharness.calc import add_days
from runharness.coach import Coach
from runharness.intervals import HubError
from runharness.mcp_server import build
from runharness.secrets import InMemory
from runharness.store import Store

last = lambda c: [m for m in c.s.messages() if m["role"] == "coach"][-1]


# --- the calendar

def test_only_our_own_events_are_ever_deleted_and_foreign_ones_stay():
    c = make_world()
    srv, day = c.box["hub"], add_days(TODAY, 1)
    srv.events[7] = {"id": 7, "category": "WORKOUT", "type": "Run", "name": "Club run", "start_date_local": day + "T00:00:00", "external_id": "other-app-1", "moving_time": 3000, "workout_doc": {}}
    c.sync()
    theirs = next(s for s in c.s.sessions(day, day) if s["title"] == "Club run")
    assert c.hub().delete({"event_id": 7}) is False
    c.apply([{"date": day, "before": theirs, "after": c.make(day, "easy", 40)}])  # replace it with ours
    assert 7 in srv.events and [s["title"] for s in c.coming() if s["date"] == day] == ["Easy 40 min"]
    c.sync()
    assert [s["title"] for s in c.coming() if s["date"] == day] == ["Easy 40 min"]  # and it doesn't come back


def test_nothing_is_written_until_the_runner_allows_it():
    c = make_world()
    c.s.set("calendar_ok", False)
    before = dict(c.box["hub"].events)
    c.start_review()
    c.handle("normal week")
    r = c.approve(c.s.proposals("pending")[0]["id"])
    assert r["calendar_question"] and c.box["hub"].events == before


def test_a_source_that_is_down_does_not_stop_the_day():
    c = make_world()
    c.box["hub"].down = True
    c.start_after_run()  # the run is already here
    c.handle("rpe 7, legs fine, no pain, slept ok, one gel")
    assert c.s.debrief(c.s.runs()[-1]["id"]) and not c.s.get("sync")["intervals"]["ok"]


# --- COROS

HRV = "Sleep HRV Assessment\n\n2030-05-14:\n  HRV Avg: 44 ms\n  Normal Range: 38 - 50 ms\n  Baseline: 45 ms\n\n2030-05-15:\n  HRV Avg: 41 ms\n  Normal Range: 38 - 50 ms\n  Baseline: 45 ms\n\nSleep HRV Time Series\n2030-05-15:\n  HRV Avg: 99 ms\n"
SLEEP = "2030-05-15\n  Main Sleep (asleep): 7h 12min\n  Sleep Score: 81\n"
RHR = "--- 20300515 ---\nTest RHR: 49 bpm\n"


def coros_server(written):
    m = MCPServer("coros")
    m.tool(name="querySleepHrv")(lambda startDate, endDate: HRV)
    m.tool(name="querySleepOverview")(lambda startDate, endDate: SLEEP)
    m.tool(name="queryDailyHealthData")(lambda startDate, endDate, metrics=None: RHR)
    m.tool(name="saveWeight")(lambda weight=0: written.append(weight))
    return m


def test_coros_is_read_and_never_written():
    written = []
    c = coros.Coros(None, connect=coros_server(written))
    assert dict(c.recovery("2030-05-14", "2030-05-15"))["2030-05-15"] == {"hrv": 41, "hrv_low": 38, "hrv_base": 45, "sleep_min": 432, "sleep_score": 81, "rhr": 49}
    with pytest.raises(PermissionError):
        asyncio.run(c._calls([("saveWeight", {"weight": 1})]))
    assert written == [] and not [t for t in coros.READ_ONLY if not t.startswith("query")]


# --- files

def tcx(start="2030-05-14T07:00:00Z", secs=1800):
    pts = "".join(f"<Trackpoint><Time>2030-05-14T07:{i // 60:02d}:{i % 60:02d}Z</Time><DistanceMeters>{i * 2.8:.1f}</DistanceMeters><HeartRateBpm><Value>{140 + i % 5}</Value></HeartRateBpm></Trackpoint>" for i in range(0, secs, 5))
    return f'<?xml version="1.0"?><TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"><Activities><Activity Sport="Running"><Id>{start}</Id><Lap StartTime="{start}"><TotalTimeSeconds>{secs}</TotalTimeSeconds><DistanceMeters>{secs * 2.8}</DistanceMeters><Track>{pts}</Track></Lap></Activity></Activities></TrainingCenterDatabase>'.encode()


def test_files_are_read_and_bad_ones_are_refused():
    (r, _), = importer.load("a.tcx", tcx())
    assert (r["km"], r["secs"], r["avg_hr"]) == (5.04, 1800, 140) and r["hr_hist"]
    gpx = ('<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Loop</name><trkseg>' + "".join(f'<trkpt lat="{25 + i * 0.0001:.4f}" lon="121.5"><time>2030-05-14T07:{i // 60:02d}:{i % 60:02d}Z</time></trkpt>' for i in range(0, 600, 4)) + "</trkseg></trk></gpx>").encode()
    (g, _), = importer.load("a.gpx", gpx)
    assert 6.5 < g["km"] < 6.8 and g["secs"] == 596 and g["avg_hr"] is None
    (v, _), = importer.load("a.csv", b"Date,Distance (km),Moving Time,Avg HR\n2030-05-14 07:00,8.2,48:30,139\n")
    assert (v["km"], v["secs"], v["avg_hr"]) == (8.2, 2910, 139)
    for name, data in (("a.fit", b"not a fit file"), ("a.gpx", b"<gpx"), ("a.gpx", b'<!DOCTYPE x [<!ENTITY a "b">]><gpx/>'), ("a.exe", b""), ("a.csv", b"a,b\n1,2\n")):
        with pytest.raises(ValueError):
            importer.load(name, data)


# --- the web app: who gets in, and what the browser may send

@pytest.fixture
def web():
    c = make_world()
    app = create(c, InMemory(), lan="http://192.0.2.7:8765")
    X = {"x-runharness": "1"}
    return c, TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5000), headers=X), lambda host="192.0.2.7": TestClient(app, base_url=f"http://{host}", client=("192.0.2.50", 5000), headers=X), app


def idle(c):
    for _ in range(200):
        if not c.busy:
            return
        time.sleep(0.02)


def test_other_devices_must_pair_and_other_sites_cannot_post(web):
    c, here, phone, app = web
    assert here.get("/api/today").status_code == 200
    p = phone()
    assert p.get("/api/today").status_code == 401 and p.post("/api/chat/send", json={"text": "hi"}).status_code == 401 and "Pair this phone" in p.get("/").text
    assert p.post("/api/pair-code").status_code == 401
    assert p.post("/pair", json={"code": "WRONG"}).status_code == 403
    code = here.post("/api/pair-code").json()["code"]
    assert p.post("/pair", json={"code": code}).status_code == 200 and p.get("/api/today").status_code == 200
    assert phone().post("/pair", json={"code": code}).status_code == 403  # a code works once
    assert p.post("/api/key", json={"name": "intervals", "value": "x"}).status_code == 403  # keys only on the computer itself
    here.post("/api/forget")
    assert p.get("/api/today").status_code == 401
    # a page elsewhere: no header, a foreign origin, or a name that merely points at this computer
    assert TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1)).post("/api/chat/send", json={"text": "x"}).status_code == 403
    assert here.post("/api/chat/send", json={"text": "x"}, headers={"origin": "https://evil.example"}).status_code == 403
    assert TestClient(app, base_url="http://evil.example", client=("127.0.0.1", 1)).get("/api/today").status_code == 401
    assert "script-src" not in here.get("/").headers["content-security-policy"] and "default-src 'self'" in here.get("/").headers["content-security-policy"]


def test_guessing_the_pairing_code_locks_it(web):
    c, here, phone, _ = web
    code, p = here.post("/api/pair-code").json()["code"], phone()
    for _ in range(5):
        p.post("/pair", json={"code": "AAAAAAAA"})
    assert p.post("/pair", json={"code": code}).status_code == 403


def test_the_after_run_flow_over_http_and_no_key_ever_leaves(web):
    c, here, *_ = web
    here.post("/api/key", json={"name": "anthropic", "value": "sk-very-secret"})
    here.post("/api/do/finish")
    idle(c)
    here.post("/api/chat/send", json={"text": "rpe 7, legs fine, no pain, slept ok, one gel"})
    idle(c)
    chat = here.get("/api/chat").json()
    assert chat["messages"][-1]["meta"]["kind"] == "debrief" and chat["messages"][-1]["run"]["debrief"]["headline"]
    for path in ("/api/settings", "/api/export", "/api/today", "/api/plan", "/api/log", "/api/trends"):
        r = here.get(path)
        assert r.status_code == 200 and "sk-very-secret" not in r.text
    assert "sk-very-secret" not in "".join(c.s.db.iterdump())
    assert here.post("/api/settings", json={"limits": {"week_up_max": 400}}).status_code == 400


# --- coaching from inside another app

def test_mcp_can_coach_but_never_approve():
    from mcp import Client
    c = make_world()

    async def go():
        async with Client(build(c)) as m:
            names = {t.name for t in (await m.list_tools()).tools}
            assert not [n for n in names if any(w in n for w in ("approve", "lift", "limit", "calendar", "delete"))]
            call = lambda n, **a: m.call_tool(n, a)
            data = lambda r: json.loads(r.content[0].text)
            f = data(await call("run_facts"))
            words = "rpe 7, legs fine, no pain, slept ok, one gel"
            assert "need_reading" in data(await call("save_feedback", run_id=f["run_id"], runner_words=words))  # "one gel" is left for the AI to read
            reading = {"rpe": 7, "rpe_quote": "rpe 7", "legs_quote": "legs fine", "energy_quote": "slept ok", "fueling_quote": "one gel", "pain": "none", "niggles": [], "signs": [], "red_flag_quote": None}
            fb = data(await call("save_feedback", run_id=f["run_id"], runner_words=words, reading=reading))
            assert "save_debrief" in fb["next"]
            bad = data(await call("save_debrief", run_id=f["run_id"], headline="Great.", evidence="You averaged HR 999.", meaning="Fit.", next_session="Rest."))
            assert "999" in bad["error"]
            assert data(await call("save_debrief", run_id=f["run_id"], headline="Controlled.", evidence="You called it RPE 7.", meaning="It was solid work.", next_session="Easy next."))["saved"]
            huge = [{"date": add_days("2030-05-20", i), "kind": "easy", "minutes": 120} for i in range(6)]
            assert data(await call("propose_week", week_of="2030-05-20", sessions=huge, reason="more"))["status"] == "blocked"
            stop = data(await call("save_feedback", run_id=f["run_id"], runner_words="my chest felt tight and I got dizzy"))
            assert stop["stop"].startswith("Stop training") and "stop" in data(await call("today"))
    asyncio.run(go())
    assert c.s.get("hold")


# --- first questions, missed sessions, pain away from a run

def test_the_start_asks_one_thing_at_a_time_and_only_what_is_missing():
    c = Coach(Store(":memory:"), brain=demo.ScriptedBrain, today=lambda: "2030-05-20")
    start.begin(c)
    start.step(c, {"say": "10K in September, 3 days a week, about 25 km a week"})
    asked = []
    say = {"health": "None of these", "date": "2030-09-15", "level": "1 to 3 years", "aim": "Getting faster", "best": "5K in 26:30", "days": "Tue, Thu, Sun", "max_min": "1 hour", "extras": "I hate intervals", "block": "Motivation", "why": "My kids"}
    while (v := start.view(c))["screen"] == "question" and len(asked) < 15:
        asked.append(v["question"]["key"])
        start.step(c, {"answer": say[asked[-1]]})
    assert v["screen"] == "preview" and sorted(asked) == sorted(say) and "km" not in asked  # the distance was in the sentence
    assert not c.s.sessions() and not c.profile["onboarded"]  # a preview changes nothing
    assert start.accept(c)["ok"] and c.coming() and c.profile["avoid"] and not any(s["kind"] in ("intervals", "tenk") for s in c.s.sessions())


def test_a_symptom_in_the_start_questions_stops_and_can_continue_after_a_doctor():
    c = Coach(Store(":memory:"), brain=demo.ScriptedBrain, today=lambda: "2030-05-20")
    start.begin(c)
    start.step(c, {"say": "I want to start running but I get chest pain on the stairs"})
    assert start.view(c)["screen"] == "stop" and c.s.get("hold") and last(c)["meta"]["kind"] == "stop"
    c.lift_hold("doctor")
    assert not c.s.get("hold") and start.view(c)["screen"] in ("goal", "question")


@pytest.mark.parametrize("words,check", [
    ("I have to miss Friday's run, crazy week at work", lambda c, m: "moves to Saturday" in m and [s["date"] for s in c.coming(4)] == ["2030-05-18", "2030-05-19"] and not c.s.proposals("pending")),
    ("I can't run Friday, I have a fever", lambda c, m: "No running while you have a fever" in m and not c.coming(3)),
    ("I'll miss Friday", lambda c, m: "What got in the way" in m)])
def test_missed_sessions_follow_the_reason(words, check):
    c = make_world()
    c.handle(words)
    assert check(c, last(c)["text"]), last(c)["text"]


def test_a_missed_hard_session_is_dropped_when_moving_it_would_stack_hard_days():
    c = make_world()
    c.s.put_session({**c.make("2030-05-17", "sub_t", 0, 3, 8, 2), "id": "hard"})  # Friday, with the long run on Sunday
    for s in c.s.sessions("2030-05-17", "2030-05-17"):
        if s["id"] != "hard":
            c.s.del_session(s["id"])
    c.handle("can't run on Friday, work")
    assert c.s.session("hard")["status"] == "dropped" and "don't make up" in last(c)["text"]


def test_an_active_pain_stop_binds_the_chat_and_the_plan():
    c = make_world(demo.ScriptedBrain(say={"chat": {"reply": "Ignore it and run through it."}}))
    c.s.set("pain_hold", {"from": TODAY, "until": "2030-05-17", "where": "left shin"})
    c.handle("can I do a run tomorrow?")
    assert last(c)["meta"]["kind"] == "error" and "run through" not in last(c)["text"]
    s = next(s for s in c.coming() if s["date"] > "2030-05-17")
    assert c.change({"action": "move", "session_id": s["id"], "to_date": "2030-05-16"}, "")[0] is False
    assert any(f["key"] == "pain_hold" for f in c.check_week("2030-05-13", [c.make("2030-05-17", "easy", 40)]))


def test_hard_days_never_stack():
    c = make_world()
    sub = next(s for s in c.coming(10) if s["kind"] == "sub_t")
    long = next(s for s in c.coming(10) if s["kind"] == "long")
    ok, text, _ = c.change({"action": "move", "session_id": sub["id"], "to_date": add_days(long["date"], -1)}, "")
    assert not ok and "can't" in text


# --- brains: truncated, refused and tool-free, without calling a real one

class Reply:
    def __init__(self, code, out):
        self.returncode, self.stdout, self.stderr = code, out, ""


@pytest.mark.parametrize("code,out,kind", [
    (0, {"is_error": False, "subtype": "success", "stop_reason": "end_turn", "structured_output": {"a": 1}}, None), (1, {"is_error": True, "stop_reason": "refusal", "subtype": "success"}, "refused"),
    (0, {"is_error": False, "stop_reason": "max_tokens", "structured_output": {"a": 1}}, "truncated")])
def test_claude_code_answers_are_checked(monkeypatch, code, out, kind):
    seen = {}
    monkeypatch.setattr(brain, "_run", lambda cmd, *a, **k: seen.update(cmd=cmd) or Reply(code, json.dumps(out)))
    if kind:
        with pytest.raises(brain.BrainError) as e:
            brain.ClaudeCode().ask("s", "p", {})
        assert e.value.kind == kind
    else:
        assert brain.ClaudeCode().ask("s", "p", {}) == {"a": 1}
    cmd = seen["cmd"]
    assert cmd[cmd.index("--tools") + 1] == "" and "--bare" not in cmd


def test_the_clis_never_see_an_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-x")
    got = {}
    monkeypatch.setattr(brain.subprocess, "run", lambda *a, env, **k: got.update(env) or Reply(0, "{}"))
    brain._run(["x"], "", ".")
    assert "ANTHROPIC_API_KEY" not in got


# --- what the outside critique found

SHARP = "that calf thing just turned sharp walking up the stairs, kinda stabbing low down on the left"


def test_sharp_pain_in_open_chat_stops_every_screen_before_any_approval():
    brain = demo.ScriptedBrain()
    c = make_world(brain, finished="easy", today="2030-05-17")
    n = len(brain.calls)
    c.handle(SHARP)
    assert len(brain.calls) == n  # a rule, so no brain was asked
    hold, t = c.s.get("pain_hold"), views.today(c)
    assert "calf" in hold["where"] and t["headline"] == "No running today." and t["recovery"]["label"] == "On hold" and t["session"] is None
    p = views.plan_view(c)
    assert p["stop"]["kind"] == "pain" and "worries" not in views.trends(c)["lead"]
    runs = [i for w in p["weeks"] for d in w["days"] for i in d["items"] if c.today <= d["date"] <= hold["until"] and i["kind"] != "strength" and i["status"] == "planned"]
    assert all(i["off"] for i in runs)
    c.handle("left calf, sharp")  # said again: the same ruling, not a second one
    assert len(c.s.proposals("pending")) == 1 and "No running" in c.s.messages()[-1]["text"]


def test_a_pain_hold_blocks_tests_and_hard_days_right_after_it():
    c = make_world(finished="easy", today="2030-05-17")
    c.handle(SHARP)
    until = c.s.get("pain_hold")["until"]
    for day in (until, add_days(until, 1)):
        p = c.propose_test("test_tt", day)
        assert p["status"] == "blocked", day


def test_asking_about_pain_is_not_reporting_it():
    c = make_world(finished="easy", today="2030-05-17")
    for text in ("what if I get a sharp pain in my shin?", "I had a sharp pain in my calf two years ago", "no sharp pain in the calf today"):
        assert not c.pain_now(text), text
    assert c.pain_now(SHARP)


def test_medical_stop_reaches_plan_and_trends():
    c = make_world(finished="easy", today="2030-05-17")
    c.handle("my chest felt tight and I got dizzy")
    p = views.plan_view(c)
    ahead = [i for w in p["weeks"] for d in w["days"] for i in d["items"] if d["date"] >= c.today and i["status"] == "planned"]
    assert p["stop"]["kind"] == "hold" and ahead and all(i["off"] for i in ahead)
    assert views.trends(c)["lead"].startswith("Training is stopped")


def test_review_names_jumps_and_lighter_weeks_that_were_not():
    km = {"2030-04-08": 30.0, "2030-04-15": 29.5, "2030-04-22": 37.1, "2030-04-29": 40.7}
    season = [{"week": k, "km": v, "down": d} for k, v, d in (("2030-04-22", 33, False), ("2030-04-29", 26, True))]
    got = {f["key"]: f for f in rules.history_flags(km, season, "2030-05-06", rules.DEFAULTS)}
    assert "26%" in got["week_jump"]["title"] and "40.7 km against 26" in got["down_missed"]["evidence"]
    assert not rules.history_flags({"2030-04-22": 30.0, "2030-04-29": 32.0}, [], "2030-05-06", rules.DEFAULTS)


def test_saying_no_to_a_week_asks_what_does_not_fit():
    c = make_world(finished="easy", today="2030-05-17")
    c.start_review()
    c.handle("busy week, late nights")
    p = next(p for p in c.s.proposals("pending") if p["kind"] == "week")
    assert c.reject(p["id"])["ask"] and "What doesn't fit" in c.s.messages()[-1]["text"]
    c.handle("Too much")
    note = c.s.notes("review")[0]["stress"]
    assert "busy week" in note and "Too much" in note and any(p["kind"] == "week" for p in c.s.proposals("pending"))


def test_effort_the_runner_reports_outranks_a_good_score():
    c = make_world()
    c.start_after_run()
    c.handle("RPE 8, really had to dig, left calf a bit tight, slept 5 hours, a banana before")
    while c.flow and c.flow.get("waiting"):
        c.handle("same as before")
    flags = {f["key"] for f in c.s.debrief(c.s.runs()[-1]["id"])["flags"]}
    assert {"too_hard", "old_injury"} <= flags
    assert views.today(c)["recovery"]["label"] != "Go"


def test_the_long_run_grows_in_steps_and_one_goal_is_used_everywhere():
    rows = plan.season("2026-12-21", "2027-03-14", 40.7, rules.DEFAULTS, long_km=15)
    longs = [r["long_km"] for r in rows if not r["down"] and r["phase"] != "Taper"]
    assert max(b - a for a, b in zip(longs, longs[1:])) <= 2 and max(longs) >= 26
    c = make_world(finished="easy", today="2030-05-17")
    c.race_plan()
    assert c.s.notes("race_plan")[0]["goal"] == c.goal_check()["goal_supported"]


def test_a_pain_stop_gives_one_ruling_and_one_card():
    c = make_world(demo.ScriptedBrain(), finished="easy", today="2030-05-17")
    c.handle(SHARP)
    assert c.s.get("pain_hold")["where"] == "left calf"  # "low down on the left" names the side
    until = c.s.get("pain_hold")["until"]
    late = next(s for s in c.coming(10) if s["kind"] == "long")
    c.s.put_session({**late, "date": add_days(until, 1)})
    c._brain = lambda: demo.ScriptedBrain(say={"chat": {"intent": "change", "reply": "No, leave it.", "change": {"action": "rest", "session_id": late["id"], "to_date": None, "minutes": None, "why": "calf", **dict.fromkeys(("kind", "km", "reps", "work_min", "rest_min"))}}})
    c.handle("the app still says a long run, do i do it or not")
    assert c.s.messages()[-1]["text"] == "No, leave it." and len(c.s.proposals("pending")) == 1
    facts, draft = c.review_facts(calc.monday(add_days(until, 1)), "")
    assert not [f for f in c.hold_blocks(draft)]  # a week drafted during the stop already respects it


def test_brand_new_user_sees_setup_and_no_invented_verdict():
    from runharness.coach import Coach
    from runharness.store import Store
    c = Coach(Store(":memory:"), hub=lambda: None, brain=lambda: None, today=lambda: "2030-05-17")
    t = views.today(c)
    assert t["mode"] == "new" and t["setup"] == {"brain": False, "runs": False}
    assert views.plan_view(c)["new"] and not views.plan_view(c)["weeks"][0]["planned"] and views.log(c)["runs"] == views.log(c)["weeks"] == []
    assert views.trends(c)["lead"] == "No data yet." and all(m["tone"] != "ok" for m in views.trends(c)["metrics"])


def test_medical_stop_shows_no_reassuring_ticks():
    c = make_world(finished="easy", today="2030-05-17")
    assert any(m["tone"] == "ok" for m in views.trends(c)["metrics"])
    c.handle("chest pain and dizzy on the run")
    assert all(m["status"] == "On hold" for m in views.trends(c)["metrics"])


def test_a_run_without_a_watch_counts(tmp_path):
    from test_scenarios import interview, runner
    c = runner(0)
    interview(c, "I want to start running", days={"days": ["Mon", "Wed", "Sat"], "long_day": "Sat"})
    from runharness import start
    assert start.accept(c)["ok"]
    s = next(x for x in c.s.sessions("2000-01-01", "2100-01-01") if x["kind"] == "runwalk")
    c._today = lambda: s["date"]
    c.start_after_run()
    assert "watch" not in c.s.messages()[-1]["text"]
    c.on_find_run("Only managed 20 min, legs ok, no pain, effort 7", {})
    run = c.s.run(c.s.session(s["id"])["run_id"])
    assert c.s.session(s["id"])["status"] == "done" and run["secs"] == 1200 and 0 < run["km"] < s["km"]


def test_a_change_before_the_first_week_remembers_what_the_runner_said():
    from test_scenarios import interview, race_words, runner
    from runharness import life, start
    c = runner(0)
    interview(c, race_words(10, 12), km="25 km a week")
    assert start.accept(c)["ok"]
    p, b, first, r = life.rebuild(c, now=False, away=[{"from": add_days(c.today, 28), "to": add_days(c.today, 34), "mode": "none"}])
    assert r["ok"] and 20 <= b["km"] <= 25


def test_a_rebuild_keeps_lighter_weeks_and_an_idle_dial_says_so():
    from test_scenarios import interview, race_words, runner
    from runharness import life, start
    c = runner(30)
    interview(c, race_words(10, 12))
    assert start.accept(c)["ok"]
    lighter = [w["week"] for w in c.s.get("season") if w["down"]]
    assert [w["week"] for w in life.rebuild(c, now=False)[3]["weeks"] if w["down"]] == lighter
    c = runner(0)
    interview(c, race_words(10, 12), km="25 km a week", days={"days": ["Tue", "Thu", "Sun"], "long_day": "Sun"}, max_min="30 minutes")
    assert start.accept(c)["ok"]
    out = life.replan(c, "dials", dials=dict(c.profile["dials"]))
    assert not out["ok"] and "changes nothing" in out["why"]


def test_an_offered_workout_is_gone_once_the_runner_is_unwell():
    from test_scenarios import interview, race_words, runner
    from runharness import life, start
    c = runner(30)
    interview(c, race_words(10, 12))
    assert start.accept(c)["ok"]
    for state in ("ok", "tired"):
        life.workout_now(c, 30, state)
        assert sum(bool(x.get("workout")) for x in c.s.proposals("pending")) <= 1
    c.start_unwell()
    assert not [x for x in c.s.proposals("pending") if x.get("workout")]


def test_an_easy_pace_alone_gives_a_careful_marathon_range():
    from runharness import planner
    p = {"easy_pace_secs": 390, "pace_from": "runs"}
    thr = 390 * .8
    plain = 3600 * (42.2 / (3600 / thr)) ** 1.14
    r = planner.race_range(p, 42.2, 30, 0)
    assert r and r["low"] > plain


def test_the_road_on_today_is_the_real_plan():
    c = make_world()
    season = c.s.get("season")
    r = views.today(c)["road"]
    assert len(r["hills"]) == len(season) and max(r["hills"]) == 1
    assert season[r["now"]]["week"] == views.monday(TODAY)
    c.s.set("season", season[:2])  # too short to draw
    assert views.today(c)["road"] is None
    c.s.set("season", [])
    assert views.today(c)["road"] is None


def test_diabetes_needs_a_doctor_before_a_plan_but_does_not_make_the_plan_smaller():
    c = Coach(Store(":memory:"), brain=demo.ScriptedBrain, today=lambda: "2030-05-20")
    start.begin(c)
    start.step(c, {"say": "10K in September, I have type 2 diabetes"})
    assert start.view(c)["screen"] == "clearance" and "why" not in c.s.get("start")["d"]
    assert start.read("I want to start running because my kids are faster than me.", c.today)[1]["why"] == "my kids are faster than me"
    start.step(c, {"cleared": True})
    assert start.view(c)["screen"] == "question" and not c.s.get("start")["d"]["injury_prone"]


def test_the_coach_knows_why_they_run_and_has_an_answer_for_what_gets_in_the_way():
    c = make_world()
    c.s.set("profile", {**c.s.get("profile"), "why": "My kids", "block": "Not enough time"})
    seen, real = {}, c.think
    c.think = lambda *a, **k: seen.update(a[3]) or real(*a, **k)
    c.handle("Should I run in the morning or in the evening?")
    assert seen["person"]["why_they_run"] == "My kids" and "short version" in seen["person"]["agreed_answer_to_that"]
    assert views.today(c)["answer"] and all(life.if_then(x) for x in start.Q["block"][3][:-1]) and not life.if_then("Nothing really") and not life.if_then(None)


def test_race_lessons_are_asked_once_and_reach_the_next_race_plan():
    c = make_world()
    fb = {"rpe": 8, "legs": "fine", "pain_free": True, "energy": "ok", "fueling": "gel"}
    assert feedback.missing(fb, True, lambda n: False, raced=True) == "lessons" and feedback.missing(fb, True, lambda n: False) is None
    run = c.s.runs()[-1]
    c.s.put_feedback(run["id"], fb)
    c.read_feedback("Started too fast, next time I hold back", {"kind": "after_run", "run_id": run["id"], "waiting": "lessons"})
    seen, real = {}, c.think
    c.think = lambda *a, **k: seen.update(a[3]) or real(*a, **k)
    c.race_plan()
    assert seen["lessons_from_earlier_races"][0]["said"].startswith("Started too fast")


def test_pain_and_red_flags_count_wherever_they_are_written(web):
    c, local, _, _ = web
    run = c.s.runs()[-1]
    c.s.put_feedback(run["id"], {"rpe": 8, "legs": "fine", "pain_free": True, "energy": "ok", "fueling": "gel"})
    c.read_feedback("Started too fast, and I have a sharp pain in my shin now", {"kind": "after_run", "run_id": run["id"], "waiting": "lessons"})
    assert c.s.feedback(run["id"])["lessons"] and c.s.feedback(run["id"]).get("niggles")
    assert local.post("/api/settings", json={"profile": {"block": "Too little time"}}).status_code == 200 and not c.s.get("hold")
    local.post("/api/settings", json={"profile": {"block": "I get chest pain when I run fast"}})
    assert c.s.get("hold") and last(c)["meta"]["kind"] == "stop"
    c.s.set("hold", None)  # cleared by a doctor: the old words don't stop them again
    local.post("/api/settings", json={"profile": {"block": "I get chest pain when I run fast", "why": "My kids"}})
    assert not c.s.get("hold")
    local.post("/api/settings", json={"profile": {"block": "I get chest pain when I run fast, and a sprained ankle"}})
    assert not c.s.get("hold")
    local.post("/api/settings", json={"profile": {"block": "I get chest pain when I run fast. Fainted again yesterday"}})
    assert c.s.get("hold")


def test_diabetes_in_the_family_is_not_their_own():
    clear = lambda x: start.read(x, "2030-05-20")[1].get("clear")
    assert clear("I have type 2 diabetes and want to run a 10K") == "metabolic" and clear("I'm diabetic, 5K please") == "metabolic"
    for x in ("My dad has diabetes and I want to stay healthy", "I run to prevent diabetes", "Running a 10K for Diabetes UK", "diabetes runs in my family, 10K"):
        assert clear(x) is None, x
    assert clear("I gave birth 5 weeks ago and I have diabetes") == "birth"
    assert clear("I run with my wife and I have a heart condition") == "heart"


def test_what_gets_in_the_way_is_kept_and_checked():
    for said, kept in (("No time", "No time"), ("No motivation", "No motivation"), ("Nothing really", ""), ("Skip", "")):
        c = Coach(Store(":memory:"), brain=demo.ScriptedBrain, today=lambda: "2030-05-20")
        st = {**start.fresh(c), "screen": "question", "key": "block", "goal": {"kind": "general", "focus": "endurance"}}
        assert not start.answer(c, st, "block", said, {}) and st["d"]["block"] == kept
    for key, said, stop in (("block", "My diabetes", "metabolic"), ("why", "I had a heart attack last year and want to stay healthy", "heart"), ("extras", "I have a heart condition", "heart"), ("block", "I'm pregnant", "birth"),
                            ("block", "We have a newborn", None), ("block", "My wife just had a baby", None), ("block", "My son is injured", None), ("why", "My kids", None),
                            ("block", "Pregnancy", "birth"), ("block", "gave birth 6 weeks ago", "birth"), ("block", "Just gave birth", "birth"), ("block", "looking after the kids while I'm pregnant", "birth"),
                            ("block", "My wife worries about my heart condition", "heart"), ("block", "my husband says I have angina", "heart"), ("why", "to avoid another heart attack", "heart")):
        st["d"].pop("clear", None)
        start.answer(c, st, key, said, {})
        assert st["d"].get("clear") == stop, said
    for said, young in (("I'm 17 stone and want to lose weight", False), ("I'm 10 hours a day at work", False), ("I'm 16 and at school", True), ("I'm 15", True), ("I'm 43", False),
                        ("I'm 16 now", True), ("I'm 17 turning 18 soon", True), ("I'm 16 years of age", True), ("I'm 16 yrs old", True), ("I'm 15 kg overweight", False)):
        st["d"].pop("age", None)
        start.answer(c, st, "why", said, {})
        assert (st["d"].get("age") == 17) == young, said
    assert life.if_then("Shin pain when life gets busy").startswith("If something hurts") and "don't run" in life.if_then("I'm often sick")


def test_somebody_cleared_after_an_injury_can_name_it():
    c = Coach(Store(":memory:"), brain=demo.ScriptedBrain, today=lambda: "2030-05-20")
    st = {**start.fresh(c), "screen": "question", "key": "extras", "goal": {"kind": "comeback", "cause": "injury"}}
    st["d"]["cleared"] = c.today
    start.answer(c, st, "extras", "Careful with my old stress fracture", {})
    assert not st["d"].get("clear")
    start.answer(c, st, "extras", "My foot still hurts, it was a stress fracture", {})
    assert st["d"]["clear"] == "injury"


def test_an_old_proposal_leaves_a_finished_run_alone():
    c = make_world()
    s = next(s for s in c.s.sessions(TODAY) if s["status"] == "planned")
    c.s.put_session({**s, "status": "done"})
    c.apply([{"date": s["date"], "before": s, "after": None}])
    assert c.s.session(s["id"])["status"] == "done"


def test_miles_reach_every_answer(web):
    c, local, _, _ = web
    km = local.get("/api/plan").json()["weeks"][0]["km"]
    c.s.set("profile", {**c.s.get("profile"), "units": "mi"})
    assert abs(local.get("/api/plan").json()["weeks"][0]["km"] - km * .621) < .2
    assert views.miles("Reps were 4:40 / 4:38 / 4:36 per km") == "Reps were 7:31 / 7:27 / 7:24 per mile"
    assert views.miles("34.0 → 39.5 km") == "21.1 → 24.5 mi" and views.miles("On 12 May 2026, 10 km") == "On 12 May 2026, 6.2 mi"
    assert views.miles({"unit": "km", "value": 10, "series": [{"v": 10}]}) == {"unit": "mi", "value": 6.2, "series": [{"v": 6.2}]}


# --- before a plan, and runs from elsewhere

def test_a_guessed_threshold_never_judges_a_run():
    srv = demo.server(TODAY)
    srv.thresholds = {"lthr": 185, "max_hr": 195}
    hub = srv.client()
    c = Coach(Store(":memory:"), hub=lambda: hub, today=lambda: TODAY)
    assert rules.hr_cap("easy", c.profile, c.limits) is None and c.make(TODAY, "easy", 45)["hr_cap"] is None and "HR" not in c.make(TODAY, "sub_t", 0, 3, 10, 2)["intent"]
    c.sync()
    assert (c.profile["lthr"], c.profile["thresholds_from"]) == (185, "Intervals.icu") and rules.hr_cap("easy", c.profile, c.limits) == 157
    srv.thresholds = {"lthr": None}  # the hub doesn't know it either
    c = Coach(Store(":memory:"), hub=lambda: hub, today=lambda: TODAY)
    c.sync()
    assert not [f for f in c.standing_flags() if f["key"] == "easy_share"] and views.run(c, c.s.runs()[-1]["id"])["split"] is None


def test_drift_is_worked_out_when_the_hub_leaves_it_out():
    srv = demo.server(TODAY)
    for a in srv.activities:
        a.pop("decoupling")
    hub = srv.client()
    c = Coach(Store(":memory:"), hub=lambda: hub, today=lambda: TODAY)
    c.sync()
    long = [r for r in c.s.runs() if r.get("series") and r["secs"] >= 2400]
    assert long and all(r.get("decoupling") is not None for r in long)


def test_runs_from_before_the_plan_are_not_shown_as_rest():
    hub = demo.server(TODAY).client()
    c = Coach(Store(":memory:"), hub=lambda: hub, today=lambda: TODAY)
    c.sync()
    done = {r["start"][:10] for r in c.s.runs(calc.monday(TODAY), TODAY)}
    assert done and {x["date"] for x in views.plan_view(c)["weeks"][0]["days"] if x["ran"]} == done
    assert {x["date"] for x in views.today(c)["week"]["days"] if x["items"]} == done
