"""RunHarness as an MCP server, so the runner can also coach from inside Claude Code, Codex or another app.

The connected AI gets facts and can save feedback, a debrief or a proposal. It cannot approve anything, change limits, lift a
stop or write to the calendar: those need the runner, in the RunHarness app.
"""
from mcp.server import MCPServer

from . import feedback, prompts, rules
from .brain import BrainError
from .calc import add_days, monday

GUIDE = prompts.COACH + """

You work through RunHarness tools. After a run: call run_facts, then save_feedback with the runner's exact words, and ask only for what it says
is missing, one question at a time. Then write the debrief and call save_debrief. If any tool returns "stop", show that text word for word and
end the training talk. You can propose changes; only the runner can approve them, in the RunHarness app."""


def build(coach):
    mcp = MCPServer("runharness", instructions=GUIDE)
    c = coach

    def stopped():
        h = c.s.get("hold")
        return {"stop": "Training is stopped: " + ", ".join(h["what"]) + ". The runner needs to see a doctor before any training. Only they can lift this, in the RunHarness app."} if h else None

    @mcp.tool()
    def today() -> dict:
        """Next session, recovery, load, flags, and proposals waiting for the runner."""
        return stopped() or {"today": c.today, "phase": c.phase(), "next_session": c.brief(c.next_session()), "coming": [c.brief(s) for s in c.coming(9)], "recovery": c.recovery(), "load": c.load_now(),
                             "flags": c.standing_flags(), "pain_hold": c.s.get("pain_hold"), "easy_only": c.s.get("easy_only"), "waiting_for_ok": [{"title": p["title"], "reason": p["reason"]} for p in c.s.proposals("pending")]}

    @mcp.tool()
    def run_facts() -> dict:
        """The latest run that has no debrief yet: laps, plan against actual, recovery, flags, and what feedback is still missing."""
        if x := stopped():
            return x
        c.sync()
        run = next((r for r in reversed(c.s.runs(add_days(c.today, -3))) if not c.s.debrief(r["id"])), None)
        if not run:
            return {"run": None, "note": "No new run."}
        s, fb = c.s.session(run.get("session_id") or ""), c.s.feedback(run["id"]) or {"words": []}
        fl = rules.run_flags(run, s, fb, c.profile, c.limits) + c.standing_flags()
        return {"run_id": run["id"], "facts": c.run_facts(run, s, fb, fl, {"text": ""})}

    @mcp.tool()
    def save_feedback(run_id: str, runner_words: str, reading: dict | None = None) -> dict:
        """Save what the runner said, word for word. Returns the next question to ask, or the decision once everything is known.
        If it returns need_reading, call again with the same words and `reading` filled in from them, quoting exactly."""
        if x := stopped():
            return x
        run = c.s.run(run_id)
        if not run:
            return {"error": "Unknown run_id."}
        if (c.flow or {}).get("run_id") != run_id:
            c.set_flow({"kind": "after_run", "run_id": run_id})
        waiting = c.flow.get("waiting")
        fb = c.s.feedback(run_id) or {}
        if not rules.red_flags(runner_words) and reading is None and not feedback.quick(runner_words, waiting)[1] and not feedback.answer({"niggles": [dict(n) for n in fb.get("niggles") or []]}, waiting, runner_words):
            return {"need_reading": feedback.SCHEMA, "rules": feedback.SYSTEM}

        class Given:
            name = label = "mcp"

            def ask(self, *_):
                return reading
        outer, c._brain, c.defer = c._brain, Given, True
        try:
            c.handle(runner_words)
        finally:
            c._brain, c.defer = outer, False
        if x := stopped():
            return {"stop": rules.stop_message([{"what": w} for w in c.s.get("hold")["what"]])}
        f, fb = c.flow or {}, c.s.feedback(run_id)
        return {"saved": fb, "ask_next": feedback_question(f), "decision": (f.get("decision") or {}).get("text"), "flags": f.get("flags"),
                "next": "Write the debrief and call save_debrief." if f.get("decided") else None}

    @mcp.tool()
    def save_debrief(run_id: str, headline: str, evidence: str, meaning: str, next_session: str, today_note: str = "") -> dict:
        """Save the debrief you wrote. Numbers must come from run_facts, and it can't contradict a limit. today_note: one sentence for the app's first screen."""
        f = c.flow or {}
        if x := stopped():
            return x
        if f.get("run_id") != run_id or not f.get("decided"):
            return {"error": "Save the runner's feedback first and answer what is missing."}
        outer = c._brain

        class Written:
            name, label = "mcp", "Coached over MCP"

            def ask(self, *_):
                return {"headline": headline, "evidence": evidence, "meaning": meaning, "flag_note": None, "next": next_session, "today_note": today_note,
                        "change": {"action": "none", "session_id": None, "to_date": None, "minutes": None, "why": None}}
        try:
            c._brain = Written
            c.finish(f)
        except BrainError as e:
            return {"error": e.message}
        finally:
            c._brain = outer
            c.busy = None
        d = c.s.debrief(run_id)
        return {"saved": True, "decision": d["decision"]["text"]} if d else {"error": c.s.messages()[-1]["text"]}

    @mcp.tool()
    def review_facts(life_and_next_week: str) -> dict:
        """Six weeks of volume, intensity, load, recovery and feedback, plus a draft of next week that respects every limit."""
        if x := stopped():
            return x
        if why := c.after_race(c.review_week()):
            return {"error": why}
        c.sync()
        return c.review_facts(c.review_week(), life_and_next_week)[0]

    @mcp.tool()
    def propose_week(week_of: str, sessions: list[dict], reason: str) -> dict:
        """Propose a week (Monday date). Each session: date, kind (easy, recovery, long, sub_t, tempo, mp, intervals, strength), minutes,
        reps, work_min, rest_min, note. The runner approves it in the app. A week that breaks a limit is blocked, with the reason."""
        if x := stopped():
            return x
        try:
            if monday(week_of) != week_of:
                return {"error": "week_of must be a Monday."}
            if why := c.after_race(week_of):
                return {"error": why}
            built = c.build_week(week_of, sessions)
        except (ValueError, KeyError, TypeError) as e:
            return {"error": str(e)}
        p = c.propose_week(week_of, built, reason[:400])
        return {"status": p["status"], "summary": p["summary"], "flags": p["flags"], "note": "The runner decides in the RunHarness app."}

    @mcp.tool()
    def change_session(session_id: str, action: str, reason: str, to_date: str | None = None, minutes: float | None = None) -> dict:
        """Make one planned session easier or move it: ease, shorten, move or rest. Small changes are applied, big ones wait for the runner."""
        if x := stopped():
            return x
        ok, text, pid = c.change({"action": action, "session_id": session_id, "to_date": to_date, "minutes": minutes}, reason[:200])
        return {"ok": ok, "result": text, "waiting_for_ok": bool(pid)}

    @mcp.tool()
    def search_sources(question: str) -> dict:
        """Excerpts from the runner's own training sources. Cite them by title. If nothing comes back, say their sources don't cover it."""
        return {"excerpts": c.s.search(question)}

    return mcp


def feedback_question(flow):
    from .coach import QUESTIONS
    return QUESTIONS[flow["waiting"]][0] if flow.get("waiting") else None
