"""All arithmetic. Nothing here is ever asked of a brain."""
import re
from collections import defaultdict
from datetime import date, timedelta
from functools import lru_cache
from statistics import mean, stdev

D = date.fromisoformat
ZONES = [  # % of LTHR, upper bound inclusive
    ("Easy", 85), ("Marathon", 90), ("Tempo", 95), ("Sub-threshold", 98), ("Threshold", 100), ("Above", 999)]


@lru_cache(4096)
def monday(d):
    d = D(d) if isinstance(d, str) else d
    return (d - timedelta(days=d.weekday())).isoformat()


@lru_cache(8192)  # building a plan asks for the same few dates thousands of times
def add_days(d, n):
    return (D(d) + timedelta(days=n)).isoformat()


def pace(secs, km):
    """'5:30' per km, or None when either side is missing."""
    if not secs or not km:
        return None
    s = round(secs / km)
    return f"{s // 60}:{s % 60:02d}"


def hm(minutes):
    m = round(minutes)
    return f"{m // 60} h {m % 60:02d}" if m >= 60 else f"{m} min"


def bpm(pct, lthr):
    return round(pct * lthr / 100)


def zones(lthr):
    out, lo = [], 0
    for name, hi in ZONES:
        out.append({"name": name, "from": lo, "to": bpm(hi, lthr) if hi < 999 else None})
        lo = bpm(hi, lthr) + 1
    return out


def hr_hist(samples, dt=1):
    """{bpm: seconds} from a heart-rate stream."""
    h = defaultdict(float)
    for x in samples:
        if x:
            h[round(x)] += dt
    return {str(k): round(v) for k, v in sorted(h.items())}


def split3(run, lthr, easy_top):
    """[easy, moderate, hard] seconds. Without a histogram, fall back to nothing rather than guess from the average."""
    out = [0, 0, 0]
    for b, secs in (run.get("hr_hist") or {}).items():
        pct = 100 * int(b) / lthr
        out[0 if pct <= easy_top + 0.5 else 1 if pct < 95.5 else 2] += secs
    return out


def weeks(runs, lthr, easy_top, rpe=None):
    """Per Monday: runs, km, minutes, load, longest run, easy/moderate/hard seconds."""
    rpe, out = rpe or {}, {}
    for r in runs:
        w = out.setdefault(monday(r["start"][:10]), dict(runs=0, km=0.0, minutes=0.0, load=0, longest_km=0.0,
                                                         split=[0, 0, 0], srpe=0.0, rpe_missing=0))
        km, minutes = r.get("km") or 0, (r.get("secs") or 0) / 60
        w["runs"] += 1
        w["km"] += km
        w["minutes"] += minutes
        w["load"] += r.get("load") or 0
        w["longest_km"] = max(w["longest_km"], km)
        w["split"] = [a + b for a, b in zip(w["split"], split3(r, lthr, easy_top))]
        if rpe.get(r["id"]):
            w["srpe"] += session_load(minutes, rpe[r["id"]])
        else:
            w["rpe_missing"] += 1
    for w in out.values():
        w.update(km=round(w["km"], 1), minutes=round(w["minutes"]), longest_km=round(w["longest_km"], 1), srpe=round(w["srpe"]))
    return dict(sorted(out.items()))


def easy_share(week_map, today, n=3):
    """Easy % of running time over the last n weeks, or None without heart-rate data."""
    since = add_days(monday(today), -7 * (n - 1))
    tot = [sum(w["split"][i] for k, w in week_map.items() if since <= k <= today) for i in range(3)]
    return round(100 * tot[0] / sum(tot)) if sum(tot) else None


def goal_secs(t):
    """'3:45' or '3:45:30' -> seconds. None when it isn't a time."""
    m = re.fullmatch(r"(\d+):(\d\d)(?::(\d\d))?", (t or "").strip())
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3] or 0) if m else None


def pct_change(new, old):
    return None if not old else round(100 * (new - old) / old, 1)


def session_load(minutes, rpe):
    return minutes * rpe


def monotony_strain(daily_loads):
    """7 daily loads (0 on rest days) -> (weekly load, monotony, strain). Monotony = mean / SD."""
    total = sum(daily_loads)
    sd = stdev(daily_loads) if len(daily_loads) > 1 else 0
    if not total or not sd:
        return round(total), None, None
    mono = mean(daily_loads) / sd
    return round(total), round(mono, 2), round(total * mono)


def recovery_score(hrv, hrv_base, hrv_low, rhr, rhr_base, w):
    """75 = baseline. HRV at the low end of normal costs 12.5, resting HR +5 costs 12.5, both linear.

    Better-than-baseline values can lift the score, but only when neither signal is below par: a high HRV
    must not hide a raised resting HR.
    """
    if None in (hrv, hrv_base, hrv_low, rhr, rhr_base) or hrv_base <= hrv_low:
        return None
    a = w["recovery_hrv_cost"] * (hrv_base - hrv) / (hrv_base - hrv_low)
    b = w["recovery_rhr_cost"] * (rhr - rhr_base) / w["rhr_delta"]
    if a > 0 or b > 0:
        a, b = max(a, 0), max(b, 0)
    else:
        a, b = max(a, -w["recovery_hrv_cost"]), max(b, -w["recovery_rhr_cost"])
    return round(max(0, 75 - a - b), 2)


def recovery_state(score, w):
    if score is None:
        return "unknown"
    return "go" if score > w["recovery_go"] else "watch" if score > w["recovery_watch"] else "easy"


def recovery(wellness, today, profile, w):
    """7-day HRV and resting HR against the runner's own baseline. Names what is missing instead of filling it in."""
    since = add_days(today, -6)
    days = {d["date"]: d for d in wellness if d["date"] <= today}
    recent = [d for k, d in days.items() if k >= since]
    older = [d for k, d in days.items() if add_days(today, -34) <= k < since]
    vals = lambda rows, key: [d[key] for d in rows if d.get(key)]
    hrv, rhr = vals(recent, "hrv"), vals(recent, "rhr")
    last = max(recent, key=lambda d: d["date"], default={})
    old_hrv, old_rhr = vals(older, "hrv"), vals(older, "rhr")
    pick = lambda key: next((d[key] for d in sorted(recent, key=lambda d: d["date"], reverse=True) if d.get(key)), None)
    base = profile.get("hrv_base") or pick("hrv_base") or (round(mean(old_hrv), 1) if len(old_hrv) >= 14 else None)
    low = profile.get("hrv_low") or pick("hrv_low") or (round(mean(old_hrv) - stdev(old_hrv), 1) if len(old_hrv) >= 14 else None)
    rbase = profile.get("rhr_base") or (round(mean(old_rhr), 1) if len(old_rhr) >= 7 else None)
    missing = [name for name, ok in (("HRV", len(hrv) >= 3), ("HRV baseline", base and low), ("resting HR", len(rhr) >= 3),
                                     ("resting HR baseline", rbase)) if not ok]
    hrv7, rhr7 = (round(mean(hrv), 1) if hrv else None), (round(mean(rhr), 1) if rhr else None)
    score = None if missing else recovery_score(mean(hrv), base, low, mean(rhr), rbase, w)
    today_row = days.get(today, {})
    return {"score": score, "state": recovery_state(score, w), "missing": missing, "hrv7": hrv7, "hrv_base": base,
            "hrv_low": low, "rhr7": rhr7, "rhr_base": rbase, "hrv_today": today_row.get("hrv"),
            "rhr_today": today_row.get("rhr"), "sleep_min": today_row.get("sleep_min"),
            "sleep_score": today_row.get("sleep_score"), "latest": last.get("date"),
            "note": "An unvalidated guide. How you feel beats it."}


def halves_drift(series, start_s=0, end_s=None):
    """Aerobic decoupling % between the first and second half of a window: how much speed-per-beat fell."""
    dt, hr, v = series["dt"], series["hr"], series["v"]
    rows = [(h, s) for i, (h, s) in enumerate(zip(hr, v)) if h and s and start_s <= i * dt < (end_s or 1e9)]
    if len(rows) < 20:
        return None
    mid = len(rows) // 2
    ratio = lambda part: mean(s for _, s in part) / mean(h for h, _ in part)
    a, b = ratio(rows[:mid]), ratio(rows[mid:])
    return round(100 * (a - b) / a, 1)


def window(series, start_s, end_s):
    dt = series["dt"]
    rows = [(h, s) for i, (h, s) in enumerate(zip(series["hr"], series["v"])) if h and s and start_s <= i * dt < end_s]
    if not rows:
        return None
    return {"hr": round(mean(h for h, _ in rows)), "pace_secs": round(1000 / mean(s for _, s in rows))}


def lt1_test(run, limits):
    """60 min at a fixed pace after a 10-min build. Drift under the limit means that HR is at or below LT1."""
    s = run.get("series")
    if not s or len(s["hr"]) * s["dt"] < 65 * 60:
        return {"ok": False, "why": "Needs about 70 minutes of heart-rate and speed data."}
    drift, w = halves_drift(s, 600, 4200), window(s, 600, 4200)
    if drift is None or not w:
        return {"ok": False, "why": "Heart-rate or speed data is missing for the 60-minute block."}
    return {"ok": True, "drift_pct": drift, "hr": w["hr"], "pace": pace(w["pace_secs"], 1),
            "at_or_below_lt1": drift < limits["lt1_drift_pct"]}


def tt_test(run):
    """30-min time trial after a 15-min warm-up: average HR of the last 20 min is about LTHR."""
    s = run.get("series")
    if not s or len(s["hr"]) * s["dt"] < 45 * 60:
        return {"ok": False, "why": "Needs the warm-up and the full 30 minutes of heart-rate data."}
    last20, whole = window(s, 25 * 60, 45 * 60), window(s, 15 * 60, 45 * 60)
    if not last20 or not whole:
        return {"ok": False, "why": "Heart-rate or speed data is missing for the trial."}
    return {"ok": True, "lthr": last20["hr"], "threshold_pace": pace(whole["pace_secs"], 1)}


def median_pace_secs(runs, lthr, lo_pct, hi_pct):
    """Median seconds per km of recent runs whose average HR sits in a % LTHR band."""
    p = sorted(r["secs"] / r["km"] for r in runs if r.get("km") and r.get("secs") and r.get("avg_hr")
               and lo_pct <= 100 * r["avg_hr"] / lthr <= hi_pct)
    return p[len(p) // 2] if p else None


def split_paces(goal_secs, km):
    return pace(goal_secs, km) if goal_secs and km else None
