"""Intervals.icu: the hub for runs, and the only place workouts are written.

Writes are idempotent. Every session has a fixed external_id, we look for it before creating, and we read it back after.
"""
import httpx

from . import calc, workout

PREFIX = "runharness-"
RUN_TYPES = {"Run", "TrailRun", "VirtualRun"}


class HubError(Exception):
    pass


class WorkoutLost(HubError):
    """The calendar kept something other than what we wrote."""


class Intervals:
    def __init__(self, key, transport=None):
        self.http = httpx.Client(base_url="https://intervals.icu/api/v1", auth=("API_KEY", key or ""), timeout=30,
                                 headers={"User-Agent": "RunHarness/0.1"}, transport=transport)

    def _call(self, method, path, **kw):
        try:
            r = self.http.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise HubError(f"Intervals.icu can't be reached ({type(e).__name__})") from None
        if r.status_code in (401, 403):
            raise HubError("Intervals.icu didn't accept the API key")
        if r.status_code == 404:
            return None
        if r.status_code == 429:
            raise HubError("Intervals.icu asked us to slow down. Try again in a few minutes")
        if r.status_code >= 400:
            raise HubError(f"Intervals.icu answered with an error ({r.status_code})")
        return r.json() if r.content else {}

    # --- reading
    def runs(self, oldest, newest):
        """(runs, number of stubs Strava doesn't let Intervals.icu share)."""
        acts = self._call("GET", "/athlete/0/activities", params={"oldest": oldest, "newest": newest}) or []
        stubs = sum(a.get("source") == "STRAVA" and not a.get("type") for a in acts)
        return [self._run(a) for a in acts if a.get("type") in RUN_TYPES], stubs

    @staticmethod
    def _run(a):
        return {"ext": str(a["id"]), "start": a["start_date_local"][:19], "name": a.get("name") or "Run",
                "km": round((a.get("distance") or 0) / 1000, 2) or None, "secs": a.get("moving_time") or None,
                "avg_hr": a.get("average_heartrate"), "max_hr": a.get("max_heartrate"), "load": a.get("icu_training_load"),
                "elev": a.get("total_elevation_gain"), "cadence": a.get("average_cadence"), "decoupling": a.get("decoupling"),
                "ctl": a.get("icu_ctl"), "atl": a.get("icu_atl"), "note": a.get("description"), "device": a.get("device_name"),
                "event_id": a.get("paired_event_id"), "temp": a.get("average_temp")}

    def detail(self, ext):
        """Laps, plus heart rate and speed every 10 s. Zone time is counted from the raw stream."""
        a = self._call("GET", f"/activity/{ext}", params={"intervals": "true"}) or {}
        laps = [{"type": i.get("type"), "name": i.get("label"), "secs": i.get("moving_time"), "km": round((i.get("distance") or 0) / 1000, 3),
                 "avg_hr": i.get("average_heartrate"), "max_hr": i.get("max_heartrate"), "pace": calc.pace(i.get("moving_time"), (i.get("distance") or 0) / 1000)}
                for i in a.get("icu_intervals") or []]
        streams = {s["type"]: s.get("data") or [] for s in self._call("GET", f"/activity/{ext}/streams", params={"types": "time,heartrate,velocity_smooth"}) or []}
        return {"laps": laps, **from_streams(streams.get("time"), streams.get("heartrate"), streams.get("velocity_smooth"))}

    def wellness(self, oldest, newest):
        rows = self._call("GET", "/athlete/0/wellness", params={"oldest": oldest, "newest": newest}) or []
        return [(d["id"], {"hrv": d.get("hrv"), "rhr": d.get("restingHR"), "sleep_min": round(d["sleepSecs"] / 60) if d.get("sleepSecs") else None,
                           "sleep_score": d.get("sleepScore"), "ctl": d.get("ctl"), "atl": d.get("atl"), "ramp": d.get("rampRate")}) for d in rows]

    def events(self, oldest, newest):
        return self._call("GET", "/athlete/0/events", params={"oldest": oldest, "newest": newest}) or []

    def thresholds(self):
        s = next((x for x in self._call("GET", "/athlete/0/sport-settings") or [] if "Run" in x.get("types", [])), {})
        return {"lthr": s.get("lthr"), "max_hr": s.get("max_hr"), "threshold_pace_secs": round(1000 / s["threshold_pace"]) if s.get("threshold_pace") else None}

    # --- writing
    def write(self, s):
        """Create or update one session, then read it back. Returns the event id. Safe to repeat."""
        ext = PREFIX + s["id"]
        body = {"start_date_local": f"{s['date']}T00:00:00", "category": "WORKOUT", "type": "WeightTraining" if s["kind"] == "strength" else "Run",
                "name": s["title"], "description": describe(s), "moving_time": round(s["minutes"] * 60), "external_id": ext, "uid": ext}
        found = self._call("GET", f"/athlete/0/events/{s['event_id']}") if s.get("event_id") else None
        if not found or found.get("external_id") != ext:
            found = next((e for e in self.events(s["date"], s["date"]) if e.get("external_id") == ext), None)
        if found:
            e = self._call("PUT", f"/athlete/0/events/{found['id']}", json=body)
        else:
            e = self._call("POST", "/athlete/0/events", params={"upsertOnUid": "true"}, json=body)
        eid = (e or {}).get("id") or (found or {}).get("id")
        back = self._call("GET", f"/athlete/0/events/{eid}")
        problems = ["It wasn't there when I read it back."] if not back else []
        if back and back.get("start_date_local", "")[:10] != s["date"]:
            problems.append(f"It landed on {back.get('start_date_local', '')[:10]} instead of {s['date']}.")
        if back and s.get("steps"):
            problems += workout.verify(workout.to_text(s["steps"], s.get("target") or "hr") if not s.get("raw") else s["raw"], back.get("workout_doc"))
        if problems:
            if back:  # better no workout on the watch than a wrong one
                self.delete({**s, "event_id": eid})
            raise WorkoutLost(f"{s['title']} on {s['date']}: " + " ".join(problems))
        return eid

    def delete(self, s):
        """Delete an event only if RunHarness created it."""
        if not s.get("event_id"):
            return False
        e = self._call("GET", f"/athlete/0/events/{s['event_id']}")
        if not e or not str(e.get("external_id") or "").startswith(PREFIX):
            return False
        self._call("DELETE", f"/athlete/0/events/{s['event_id']}")
        return True


def describe(s):
    body = s.get("raw") or workout.to_text(s.get("steps") or [], s.get("target") or "hr")
    return "\n\n".join(x for x in (s.get("intent"), body) if x)


def from_streams(t, hr, v, dt=10):
    """Raw streams -> a 10-second series and seconds per bpm. Gaps over 10 s (pauses) are not counted as running."""
    if not hr:
        return {}
    t = t or list(range(len(hr)))
    hist, bins = {}, {}
    for i, (sec, h) in enumerate(zip(t, hr)):
        step = min((t[i + 1] - sec) if i + 1 < len(t) else 1, 10)
        if h:
            hist[str(round(h))] = hist.get(str(round(h)), 0) + step
        b = bins.setdefault(int(sec // dt), ([], []))
        if h:
            b[0].append(h)
        if v and i < len(v) and v[i]:
            b[1].append(v[i])
    n = max(bins) + 1
    avg = lambda xs, d: round(sum(xs) / len(xs), d) if xs else None
    return {"hr_hist": hist, "series": {"dt": dt, "hr": [avg(bins.get(i, ([], []))[0], 0) for i in range(n)],
                                        "v": [avg(bins.get(i, ([], []))[1], 2) for i in range(n)]}}


# --- A stand-in for the real server, used by the demo and the tests. It copies the two habits that matter. ---

class FakeServer:
    """Speaks the same HTTP as Intervals.icu, including silently dropping bpm targets and unseparated repeats."""

    def __init__(self, activities=(), wellness=(), events=(), details=None, thresholds=None):
        self.activities, self.wellness, self.details = list(activities), list(wellness), details or {}
        self.events = {e["id"]: e for e in events}
        self.thresholds = thresholds or {"lthr": 172, "max_hr": 189}
        self.next_id, self.down, self.lose_reply = 9000, False, False

    def client(self):
        return Intervals("demo", transport=httpx.MockTransport(self.handle))

    def handle(self, req):
        path, q = req.url.path.removeprefix("/api/v1"), dict(req.url.params)
        ok = lambda data: httpx.Response(200, json=data)
        if self.down:
            raise httpx.ConnectError("down")
        inside = lambda d: q.get("oldest", "0") <= d <= q.get("newest", "9")
        if path == "/athlete/0/activities":
            return ok([a for a in self.activities if inside(a["start_date_local"][:10])])
        if path == "/athlete/0/wellness":
            return ok([w for w in self.wellness if inside(w["id"])])
        if path == "/athlete/0/sport-settings":
            return ok([{"types": ["Run"], **self.thresholds}])
        if path.startswith("/activity/"):
            d = self.details.get(path.split("/")[2], {})
            return ok(d.get("streams", [])) if path.endswith("/streams") else ok({"icu_intervals": d.get("laps", [])})
        if path == "/athlete/0/events" and req.method == "GET":
            return ok([e for e in self.events.values() if inside(e["start_date_local"][:10])])
        import json
        if path == "/athlete/0/events" and req.method == "POST":
            self.next_id += 1
            e = self._store(self.next_id, json.loads(req.content))
            if self.lose_reply:  # the write landed but the answer never came back
                self.lose_reply = False
                raise httpx.ReadTimeout("lost")
            return ok(e)
        eid = int(path.rsplit("/", 1)[1])
        if eid not in self.events:
            return httpx.Response(404, json={})
        if req.method == "PUT":
            return ok(self._store(eid, json.loads(req.content)))
        if req.method == "DELETE":
            return ok(self.events.pop(eid) and {})
        return ok(self.events[eid])

    def _store(self, eid, body):
        self.events[eid] = {**self.events.get(eid, {}), **body, "id": eid, "workout_doc": {"steps": lossy_parse(body.get("description") or "")}}
        return self.events[eid]


def lossy_parse(text):
    """How Intervals.icu reads workout text: 'Nx' counts only with a blank line before it and after its block."""
    out, lines, i = [], text.splitlines(), 0
    blank = lambda k: k < 0 or k >= len(lines) or not lines[k].strip()

    def leaf(line):
        m = workout.re.match(r"-\s*(?:[A-Za-z ]+)?((?:\d+(?:\.\d+)?[hms])+)\s*(.*)", line.strip())
        if not m:
            return None
        d = {"duration": workout._secs(m[1])}
        if p := workout.re.match(r"(\d+)(?:-(\d+))?%\s*LTHR", m[2], workout.re.I):
            d["hr"] = {"start": int(p[1]), "end": int(p[2] or p[1]), "units": "%lthr"}
        elif p := workout.re.match(r"(\d+)(?:-(\d+))?%\s*Pace", m[2], workout.re.I):
            d["pace"] = {"start": int(p[1]), "end": int(p[2] or p[1]), "units": "%pace"}
        return d  # an absolute bpm target is simply gone

    while i < len(lines):
        m = workout.REPS.match(lines[i].strip())
        if m:
            j = i + 1
            while not blank(j) and lines[j].strip().startswith("-"):
                j += 1
            inner = [x for x in map(leaf, lines[i + 1:j]) if x]
            k = i - 1
            before_ok = blank(k) or not lines[k].strip().startswith("-")
            # steps that belong after the block were glued on: the repeat line is ignored
            out += [{"reps": int(m[1]), "steps": inner}] if before_ok and blank(j) else inner
            i = j
            continue
        if x := leaf(lines[i]):
            out.append(x)
        i += 1
    return out
