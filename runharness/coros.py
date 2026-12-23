"""COROS official MCP server: sleep, HRV and resting HR. RunHarness only reads.

The COROS server also has tools that write workouts and weight, and its one permission covers all of them.
So the allowlist below, in code, is what keeps this read-only.
"""
import asyncio
import json
import re

from .intervals import HubError

URL = "https://mcp.coros.com/mcp"
READ_ONLY = frozenset({"querySleepHrv", "querySleepOverview", "queryDailyHealthData"})


class Coros:
    def __init__(self, auth, url=URL, connect=None):
        self.auth, self.url, self.connect = auth, url, connect  # connect: a stand-in server for tests

    async def _calls(self, calls):
        from mcp import Client
        for name, _ in calls:
            if name not in READ_ONLY:
                raise PermissionError(f"RunHarness never calls {name}: COROS is read-only here.")
        async with (Client(self.connect) if self.connect else Client(self.url, auth=self.auth, read_timeout_seconds=40)) as c:
            out = []
            for name, args in calls:
                r = await c.call_tool(name, args)
                text = "\n".join(b.text for b in r.content if getattr(b, "type", "") == "text")
                if r.is_error:
                    raise HubError("COROS couldn't answer")
                out.append(json.loads(text) if text.startswith('"') else text)
            return out

    def recovery(self, oldest, newest):
        """[(day, {hrv, hrv_low, hrv_base, sleep_min, sleep_score, rhr})]. HRV allows 7 days per request, so longer spans are split."""
        from .calc import add_days
        c = lambda d: d.replace("-", "")
        spans, a = [], oldest
        while a <= newest:
            spans.append({"startDate": c(a), "endDate": c(min(add_days(a, 6), newest))})
            a = add_days(a, 7)
        whole = {"startDate": c(oldest), "endDate": c(newest)}
        try:
            texts = asyncio.run(self._calls([("querySleepHrv", s) for s in spans] + [("querySleepOverview", whole), ("queryDailyHealthData", {**whole, "metrics": "heartRate"})]))
        except (HubError, PermissionError):
            raise
        except BaseException as e:
            if isinstance(e, (KeyboardInterrupt, SystemExit)):
                raise
            raise HubError("COROS can't be reached, or its sign-in has expired. Connect it again in Settings") from None
        days = {}
        for t in texts[:len(spans)]:
            merge(days, parse_hrv(t))
        merge(days, parse_sleep(texts[-2]))
        merge(days, parse_rhr(texts[-1]))
        return sorted(days.items())


def merge(into, more):
    for d, f in more.items():
        into.setdefault(d, {}).update(f)


def parse_hrv(text):
    """The daily assessment, not the raw time series below it."""
    out = {}
    for day, body in re.findall(r"^(\d{4}-\d\d-\d\d):\n((?:[ \t]+.*\n?)+)", text.split("Sleep HRV Time Series")[0], re.M):
        avg, rng, base = (re.search(p, body) for p in (r"HRV Avg:\s*(\d+)", r"Normal Range:\s*(\d+)\s*-\s*(\d+)", r"Baseline:\s*(\d+)"))
        if avg:
            out[day] = {"hrv": int(avg[1]), "hrv_low": int(rng[1]) if rng else None, "hrv_base": int(base[1]) if base else None}
    return out


def parse_sleep(text):
    out = {}
    for day, body in re.findall(r"^(\d{4}-\d\d-\d\d)\n((?:(?!\d{4}-\d\d-\d\d\n).*\n?)+)", text, re.M):
        dur, score = re.search(r"(?:Main Sleep \(asleep\)|Daily Sleep):\s*(?:(\d+)h)?\s*(?:(\d+)\s*min)?", body), re.search(r"Sleep Score:\s*(\d+)", body)
        mins = int(dur[1] or 0) * 60 + int(dur[2] or 0) if dur else 0
        out[day] = {"sleep_min": mins or None, "sleep_score": int(score[1]) if score else None}
    return out


def parse_rhr(text):
    out = {}
    for day, body in re.findall(r"^--- (\d{8}) ---\n((?:(?!--- ).*\n?)+)", text, re.M):
        if m := re.search(r"Test RHR:\s*(\d+)", body):
            out[f"{day[:4]}-{day[4:6]}-{day[6:]}"] = {"rhr": int(m[1])}
    return out
