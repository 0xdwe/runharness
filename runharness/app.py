"""The local web app. Bound to localhost; any other device has to be paired first."""
import hashlib
import json
import secrets as rnd
import threading
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import brain, importer, life, plan, rules, start, views
from .calc import add_days, monday

STATIC = Path(__file__).parent / "static"
LOCAL = {"localhost", "127.0.0.1", "::1"}
NO_GOAL = {"ok": False, "why": "This works on a plan that I built from a goal. Choose one in Plan first."}
KEYS = ("intervals", "anthropic", "openai", "compatible")
sha = lambda s: hashlib.sha256(s.encode()).hexdigest()
HEADERS = {b"content-security-policy": b"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'; base-uri 'none'",
           b"x-content-type-options": b"nosniff", b"referrer-policy": b"no-referrer", b"cache-control": b"no-store"}


class Gate:
    """Lets this computer in, asks every other device for its pairing cookie, and blocks other websites from posting."""

    def __init__(self, app, store):
        self.app, self.store = app, store

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        req = Request(scope)
        host = urlsplit("//" + req.headers.get("host", "")).hostname or ""
        proxied = any(h in req.headers for h in ("x-forwarded-for", "forwarded", "x-real-ip"))
        # Both must be local: the address, and the name used. A page elsewhere that points its name at 127.0.0.1 fails the second.
        scope["local"] = (req.client.host if req.client else "") in LOCAL and host in LOCAL and not proxied
        cookie = req.cookies.get("runharness", "")
        paired = bool(cookie) and sha(cookie) in self.store.get("devices", {})
        path = scope["path"]
        open_to_all = path == "/pair" or path in ("/static/style.css", "/static/icon.svg", "/static/pair.js")
        if not (scope["local"] or paired or open_to_all):
            return await (JSONResponse({"error": "pair"}, 401) if path.startswith("/api") else HTMLResponse((STATIC / "pair.html").read_text(), 401))(scope, receive, send)
        if req.method not in ("GET", "HEAD"):
            origin = req.headers.get("origin")
            if req.headers.get("x-runharness") != "1" or (origin and urlsplit(origin).netloc != req.headers.get("host")):
                return await JSONResponse({"error": "blocked"}, 403)(scope, receive, send)

        async def send_safe(msg):
            if msg["type"] == "http.response.start":
                msg["headers"] = [h for h in msg.get("headers", []) if h[0] not in HEADERS] + list(HEADERS.items())
            await send(msg)
        await self.app(scope, receive, send_safe)


def create(coach, secrets, coros=None, demo=False, lan=None):
    s, jobs, pairing = coach.s, threading.Lock(), {}

    def job(fn, *args):
        """One long task at a time, in the background, so a locked phone never loses an answer."""
        if not jobs.acquire(blocking=False):
            return JSONResponse({"error": "I'm still working on the last thing."}, 409)
        coach.busy = coach.busy or "Working on it"

        def go():
            try:
                fn(*args)
            except brain.BrainError as e:
                coach.say(f"{e.message}", kind="error")
            except Exception as e:
                coach.say(f"Something went wrong on my side ({type(e).__name__}). What you typed is saved.", kind="error", retry=bool((coach.flow or {}).get("retry")))
            finally:
                coach.busy = None
                jobs.release()
        threading.Thread(target=go, daemon=True).start()
        return JSONResponse({"ok": True})

    def api(fn):
        async def handler(req):
            raw = await req.body() if req.method == "POST" else b""
            try:
                body = json.loads(raw) if raw and req.headers.get("content-type", "").startswith("application/json") else {}
            except json.JSONDecodeError:
                return JSONResponse({"error": "That wasn't valid JSON."}, 400)
            r = await run_in_threadpool(fn, req, body if isinstance(body, dict) else {})
            if not isinstance(r, Response) and req.url.path != "/api/settings" and ((r.get("units") if isinstance(r, dict) else None) or coach.profile["units"]) == "mi":
                r = views.miles(r)
            return r if isinstance(r, Response) else JSONResponse(r)
        return handler

    # --- reading
    def today(req, b):
        return {**views.today(coach), "demo": demo, "busy": coach.busy, "sync": s.get("sync", {})}

    def chat(req, b):
        after = int(req.query_params.get("after", 0) or 0)
        msgs = s.messages(after)
        for m in msgs:
            m["proposal"] = views.proposal(s.proposal(m["meta"]["proposal"]), coach) if m["meta"].get("proposal") else None
            if m["meta"].get("kind") == "debrief":
                m["run"] = views.run(coach, m["meta"]["run_id"])
            if m["meta"].get("kind") == "review":
                m["review"] = next((n for n in s.notes("review") if n["id"] == m["meta"]["review"]), None)
        f = coach.flow or {}
        return {"messages": msgs, "busy": coach.busy, "flow": f.get("kind"), "retry": bool(f.get("retry")), "hold": bool(s.get("hold"))}

    def settings(req, b):
        p, lim, cfg = coach.profile, coach.limits, s.get("brain", {})
        have = lambda k: bool(secrets.get(k))
        kinds = [{"kind": "claude", "label": brain.ClaudeCode.label, "ready": brain.installed("claude"), "need": "Install Claude Code and sign in there.", "model": "claude-sonnet-5-6"},
                 {"kind": "codex", "label": brain.Codex.label, "ready": brain.installed("codex"), "need": "Install Codex and sign in there.", "model": ""},
                 {"kind": "anthropic", "label": brain.AnthropicAPI.label, "ready": have("anthropic"), "need": "Add your key.", "key": True, "model": "claude-opus-5-6"},
                 {"kind": "openai", "label": brain.OpenAIAPI.label, "ready": have("openai"), "need": "Add your key.", "key": True, "model": "gpt-6.2-sol"},
                 {"kind": "compatible", "label": brain.CompatAPI.label, "ready": bool(cfg.get("url")), "need": "Add its address and model. A key is optional.", "key": True, "url": True, "model": ""}]
        if demo:
            kinds.insert(0, {"kind": "demo", "label": "Demo brain (scripted)", "ready": True, "model": ""})
        from . import calc
        return {"brains": kinds, "brain": {"kind": cfg.get("kind", "demo" if demo else None), "model": cfg.get("model"), "url": cfg.get("url")}, "keys": {k: have(k) for k in KEYS}, "sync": s.get("sync", {}), "calendar": views.calendar_state(coach),
                "coros": coros.state() if coros else "off", "profile": p, "zones": calc.zones(p["lthr"]), "limits": [{"key": k, "label": v[3], "value": lim[k], "default": v[0], "min": v[1], "max": v[2]} for k, v in rules.LIMITS.items()],
                "docs": s.docs(), "devices": len(s.get("devices", {})), "local": req.scope["local"], "lan": lan, "demo": demo, "easy_cap": rules.hr_cap("easy", p, lim)}

    # --- doing
    def send(req, b):
        return job(coach.handle, str(b.get("text", ""))) if str(b.get("text", "")).strip() else {"ok": False}

    def do(req, b):
        act, arg = req.path_params["act"], b
        if act == "finish":
            def finish(text=str(arg.get("text") or "")):  # one tap on Today can carry the first answer with it
                coach.start_after_run(arg.get("run_id"))
                if text and (coach.flow or {}).get("kind") == "after_run":
                    coach.handle(text)
            return job(finish)
        if act == "retry":
            return job(coach.retry)
        if act == "review":
            return job(coach.start_review)
        if act == "missed":
            return job(coach.start_missed)
        if act == "unwell":
            return job(coach.start_unwell)
        if act in ("too_hard", "too_easy"):
            return job(life.feel, coach, act.removeprefix("too_"))
        if act == "workout" and isinstance(arg.get("minutes"), (int, float)) and arg.get("state") in ("tired", "ok", "fresh"):
            return job(life.workout_now, coach, int(arg["minutes"]), arg["state"])
        if act == "away":
            return reply(life.away(coach, day(arg.get("from")), day(arg.get("to")), str(arg.get("mode"))))
        if act == "days":
            return reply(life.days_changed(coach, arg.get("days") or [], arg.get("long_day")) if coach.profile.get("goal") else NO_GOAL)
        if act == "dials" and isinstance(arg.get("dials"), dict):
            new = {k: max(-2, min(2, int(arg["dials"].get(k) or 0))) for k in ("volume", "difficulty")}
            return reply(life.replan(coach, "You turned the dials.", title="Your plan on the new dials", dials=new) if coach.profile.get("goal") else NO_GOAL)
        if act == "peak":
            return reply(life.peak(coach, km_of(arg.get("km")), km_of(arg.get("long")), bool(arg.get("sure")), bool(arg.get("safe"))))
        if act == "week_km" and km_of(arg.get("km")):
            return reply(life.week_target(coach, monday(day(arg.get("week"))), km_of(arg["km"]), km_of(arg.get("long")), bool(arg.get("sure"))))
        if act == "edit":
            return reply(life.edit(coach, {**arg, "km": km_of(arg.get("km"))}, bool(arg.get("sure"))))
        if act == "prefs":
            return reply(life.prefs(coach, arg) if coach.profile.get("goal") else NO_GOAL)
        if act == "race_date":
            return reply(life.race_date(coach, day(arg.get("date"))))
        if act == "tuneup" and isinstance(arg.get("km"), (int, float)) and 3 <= arg["km"] <= 42.2:
            return reply(life.tuneup(coach, arg["km"], day(arg.get("date")), str(arg.get("name") or "")[:60]))
        if act == "move":
            return life.move(coach, str(arg.get("id") or ""), str(arg.get("to") or ""), bool(arg.get("sure")))
        if act == "stop_flow":
            coach.set_flow(None)
            coach.say("Okay, we'll leave it there. What you told me is saved.")
            return {"ok": True}
        if act == "phase":
            return job(coach.phase_review)
        if act == "race":
            return job(coach.race_plan)
        if act == "sync":
            return job(lambda: (coach.sync(), coach.morning(), s.get("calendar_ok") and coach.profile.get("goal") and coach.push()))
        if act == "push":
            return {"ok": True, "problems": coach.push()}
        if act == "lift":
            return job(coach.lift_hold, "not_a_symptom" if arg.get("how") == "not_a_symptom" else "doctor")
        if act == "reassess":
            coach.reassess(bool(arg.get("better")))
            return {"ok": True}
        if act == "test" and arg.get("kind") in ("test_lt1", "test_tt") and add_days(coach.today, 0) < str(arg.get("date")) <= add_days(coach.today, 60):
            return views.proposal(coach.propose_test(arg["kind"], arg["date"]), coach)
        return JSONResponse({"error": "I can't do that."}, 400)

    def day(x):
        """A date from outside, or one far in the past that every check refuses."""
        try:
            return date.fromisoformat(str(x)).isoformat()
        except ValueError:
            return "1970-01-01"

    def km_of(x):
        """A distance the runner typed, in km."""
        return round(x * (1.609 if coach.profile["units"] == "mi" else 1), 1) if isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0 else None

    def reply(r):
        """A rebuilt plan goes back as a before and after to approve, or as the reason why not."""
        if r.get("proposal"):
            r = {**r, "proposal": views.proposal(s.proposal(r["proposal"]), coach)}
        return JSONResponse(views.miles(r) if coach.profile["units"] == "mi" else r, 200 if r["ok"] or r.get("ask") else 409)

    def begin(req, b):
        if req.method == "GET":
            if not s.get("start"):
                start.begin(coach)
            return {**start.view(coach), "busy": coach.busy}
        if b.get("accept"):
            r = start.accept(coach)
            if r["ok"] and s.get("calendar_ok"):
                job(coach.push)
            return JSONResponse(r, 200 if r["ok"] else 409)
        if b.get("cancel"):
            s.set("start", None)
            return {"ok": True}
        with coach.lock:
            start.step(coach, b)
        st = s.get("start") or {}
        if st.get("screen") == "preview" and not st.get("note") and not st.get("kept") and not b.get("dials"):
            job(start.personalise, coach)
        return {**start.view(coach), "busy": coach.busy}

    def one_week(req, b):
        m = monday(day(req.path_params["m"]))
        return {**views.week(coach, m), "row": next((w for w in s.get("season", []) if w["week"] == m), None)}

    def decide(req, b):
        what, pid = req.path_params["what"], req.path_params["pid"]
        r = coach.approve(pid, sure=what == "anyway") if what in ("approve", "anyway") else coach.reject(pid)
        return JSONResponse(r, 200 if r["ok"] else 409)

    def save(req, b):
        if "limits" in b:
            new = {}
            for k, v in b["limits"].items():
                if k not in rules.LIMITS or not isinstance(v, (int, float)) or not rules.LIMITS[k][1] <= v <= rules.LIMITS[k][2]:
                    lo, hi, name = (*rules.LIMITS[k][1:3], rules.LIMITS[k][3]) if k in rules.LIMITS else (0, 0, k)
                    return JSONResponse({"error": f"{name}: choose a number from {lo:g} to {hi:g}."}, 400)
                new[k] = v
            merged = {**coach.limits, **new}
            if merged["week_up_normal"] > merged["week_up_max"] or merged["down_week_min"] > merged["down_week_max"] or merged["recovery_watch"] >= merged["recovery_go"] or merged["sub_t_low"] >= merged["sub_t_high"]:
                return JSONResponse({"error": "The lower limit has to stay below the upper one."}, 400)
            s.set("limits", {**s.get("limits", {}), **new})
        if "profile" in b:
            p, err = clean_profile(b["profile"], coach.profile)
            if err:
                return JSONResponse({"error": err}, 400)
            old = coach.profile
            s.set("profile", {**s.get("profile", {}), **p})
            for k in ("why", "block", "injuries", "climate"):  # only new words: an old entry must not stop training again after a doctor's yes
                if p.get(k) and not s.get("hold") and (hits := rules.red_flags(rules.added(p[k], old.get(k)))):
                    with coach.lock:
                        s.say("me", p[k])
                        coach.medical_stop(p[k], hits, settings=True)
        if "brain" in b:
            k = b["brain"].get("kind")
            if k not in brain.KINDS and not (demo and k == "demo"):
                return JSONResponse({"error": "I don't know that brain."}, 400)
            s.set("brain", {"kind": k, "model": str(b["brain"].get("model") or "")[:80], "url": str(b["brain"].get("url") or "")[:200]})
        if "calendar_ok" in b:
            if b["calendar_ok"] and not req.scope["local"] and not s.get("calendar_ok"):
                return JSONResponse({"error": "Allow calendar writing from the computer RunHarness runs on."}, 403)
            s.set("calendar_ok", bool(b["calendar_ok"]))
        return {"ok": True}

    def key(req, b):
        if not req.scope["local"]:
            return JSONResponse({"error": "Add keys on the computer RunHarness runs on, not over the network."}, 403)
        if demo:
            return JSONResponse({"error": "This is the demo. Start RunHarness without --demo to connect your own accounts."}, 400)
        name, value = b.get("name"), str(b.get("value") or "").strip()
        if name not in KEYS:
            return JSONResponse({"error": "I don't know that key."}, 400)
        secrets.set(name, value) if value else secrets.delete(name)
        return {"ok": True}

    def try_brain(req, b):
        from .brain import STR, BrainError, ask, obj
        t = time.time()
        try:
            r = ask(coach.brain(), "You answer in JSON.", 'Reply with {"ok": "ready"}.', obj(ok=STR)) if not (demo and s.get("brain", {}).get("kind", "demo") == "demo") else {"ok": "ready"}
            return {"ok": bool(r["ok"]), "seconds": round(time.time() - t, 1)}
        except BrainError as e:
            return {"ok": False, "error": e.message}

    def connect_coros(req, b):
        if demo or not coros or not req.scope["local"]:
            return JSONResponse({"error": "Connect COROS on the computer RunHarness runs on, without --demo."}, 400)
        return job(lambda: (coros.connect(), coach.sync(), coach.say("COROS is connected. I'll read sleep, HRV and resting heart rate from it.")))

    async def upload(req):
        name, data = req.query_params.get("name", "file"), b""
        async for part in req.stream():
            data += part
            if len(data) > importer.MAX:
                return JSONResponse({"error": "That file is too large."}, 413)
        kind = req.query_params.get("kind")
        try:
            if kind == "source":
                if not name.lower().endswith((".txt", ".md")):
                    raise ValueError("Sources can be .txt or .md files, or pasted text.")
                s.add_doc(req.query_params.get("title") or name.rsplit(".", 1)[0], data.decode("utf-8", "replace")[:2_000_000])
                return JSONResponse({"ok": True, "text": f"Added {name}."})
            runs = await run_in_threadpool(importer.load, name, data)
            states = [s.add_run(r, "file", sid)[1] for r, sid in runs]
            coach.link_runs()
            new, dup = states.count("new"), len(states) - states.count("new")
            return JSONResponse({"ok": True, "text": " ".join(x for x in (f"Added {new} run{'s' if new != 1 else ''}." if new else "", f"{dup} {'were' if dup != 1 else 'was'} already here, so I kept one copy." if dup else "") if x)})
        except ValueError as e:
            return JSONResponse({"error": str(e)}, 400)

    def source(req, b):
        if req.method == "DELETE":
            s.del_doc(req.path_params["did"])
        elif not str(b.get("title", "")).strip() or len(str(b.get("text", ""))) < 40:
            return JSONResponse({"error": "Give it a title and paste the text."}, 400)
        else:
            s.add_doc(b["title"].strip()[:200], b["text"][:2_000_000], str(b.get("author", ""))[:120], str(b.get("url", ""))[:400])
        return {"ok": True}

    def export(req, b):
        data = {"runs": s.runs(), "feedback": {r["id"]: s.feedback(r["id"]) for r in s.runs()}, "debriefs": {r["id"]: s.debrief(r["id"]) for r in s.runs()}, "sessions": s.sessions(), "proposals": s.proposals(), "wellness": s.wellness(),
                "messages": s.messages(limit=100000), "profile": coach.profile, "limits": coach.limits, "season": s.get("season", []), "reviews": s.notes("review"), "tests": s.notes("test"),
                "race_plans": s.notes("race_plan"), "phase_reviews": s.notes("phase"), "sources": [dict(r) for r in s.q("select title,author,url,added,text from docs")]}
        return Response(json.dumps(data, ensure_ascii=False, indent=1), media_type="application/json", headers={"content-disposition": f'attachment; filename="runharness-{coach.today}.json"'})

    # --- pairing
    def pair_code(req, b):
        if not req.scope["local"]:
            return JSONResponse({"error": "Only on the computer RunHarness runs on."}, 403)
        pairing.update(code="".join(rnd.choice("23456789ABCDEFGHJKMNPQRSTUVWXYZ") for _ in range(8)), until=time.time() + 600, tries=5)
        return {"code": pairing["code"], "lan": lan}

    def pair(req, b):
        if req.method == "GET":
            return HTMLResponse((STATIC / "pair.html").read_text())
        ok = pairing.get("code") and time.time() < pairing["until"] and pairing["tries"] > 0
        if ok and rnd.compare_digest(str(b.get("code", "")).upper().strip().encode(), pairing["code"].encode()):
            pairing.clear()
            token = rnd.token_urlsafe(32)
            s.set("devices", {**s.get("devices", {}), sha(token): coach.today})
            r = JSONResponse({"ok": True})
            r.set_cookie("runharness", token, max_age=180 * 86400, httponly=True, samesite="strict")
            return r
        if pairing:
            pairing["tries"] -= 1
        return JSONResponse({"error": "That code isn't right, or it has expired. Make a new one in Settings on your computer."}, 403)

    def forget(req, b):
        s.set("devices", {})
        return {"ok": True}

    R = lambda path, fn, *m: Route(path, api(fn), methods=list(m or ("GET",)))
    return Starlette(routes=[
        Route("/", lambda r: FileResponse(STATIC / "index.html")), Mount("/static", StaticFiles(directory=STATIC)),
        R("/api/today", today), R("/api/chat", chat), R("/api/chat/send", send, "POST"), R("/api/do/{act}", do, "POST"), R("/api/plan", lambda r, b: views.plan_view(coach)), R("/api/log", lambda r, b: views.log(coach)),
        R("/api/run/{rid}", lambda r, b: views.run(coach, r.path_params["rid"]) or JSONResponse({"error": "I can't find that run."}, 404)), R("/api/trends", lambda r, b: views.trends(coach)),
        R("/api/start", begin, "GET", "POST"), R("/api/week/{m}", one_week), R("/api/proposal/{pid}/{what:str}", decide, "POST"), R("/api/settings", settings), R("/api/settings", save, "POST"), R("/api/key", key, "POST"), R("/api/brain/test", try_brain, "POST"), R("/api/coros", connect_coros, "POST"),
        Route("/api/upload", upload, methods=["POST"]), R("/api/source", source, "POST"), R("/api/source/{did}", source, "DELETE"), R("/api/export", export), R("/api/pair-code", pair_code, "POST"), R("/api/forget", forget, "POST"),
        R("/pair", pair, "GET", "POST")], middleware=[Middleware(Gate, store=s)])


def clean_profile(b, old):
    """Only known fields, only sane values. Zones follow from the threshold, so it is the one that matters most."""
    out = {}
    for k, lo, hi, name in (("lthr", 110, 215, "Threshold heart rate"), ("max_hr", 130, 235, "Max heart rate"), ("hrv_base", 10, 250, "HRV baseline"), ("hrv_low", 5, 250, "HRV normal low"), ("rhr_base", 28, 110, "Resting HR baseline")):
        if k in b:
            v = b[k]
            if v in (None, "") and k not in ("lthr", "max_hr"):
                out[k] = None
            elif not isinstance(v, (int, float)) or not lo <= v <= hi:
                return None, f"{name}: choose a number from {lo} to {hi}."
            else:
                out[k] = v
    m = {**old, **out}
    if m["lthr"] >= m["max_hr"]:
        return None, "Threshold heart rate has to be below max heart rate."
    if m.get("hrv_base") and m.get("hrv_low") and m["hrv_low"] >= m["hrv_base"]:
        return None, "The HRV normal low has to be below the baseline."
    if "days" in b:
        out["days"] = [d for d in plan.WD if d in b["days"]]
        if len(out["days"]) < 2:
            return None, "Pick at least two running days."
    if "long_day" in b or "days" in b:
        long = b.get("long_day", old["long_day"])
        days = out.get("days", old["days"])
        out["long_day"] = long if long in days else days[-1]
    if "strength_days" in b:
        out["strength_days"] = [d for d in plan.WD if d in b["strength_days"]]
    for k in ("injuries", "climate", "devices", "history", "why", "block"):
        if k in b:
            out[k] = str(b[k])[:500]
    if "goals" in b:
        out["goals"] = {g: str(b["goals"].get(g) or "")[:60] for g in "ABC" if b["goals"].get(g)}
    if "lthr" in out and out["lthr"] != old["lthr"]:
        out["thresholds_from"] = "set by you"
    return out, None
