"""File import, for when a service is down or not connected: FIT, TCX, GPX and CSV."""
import csv
import hashlib
import io
import math
import re
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from . import calc
from .intervals import from_streams

MAX = 30_000_000


def load(name, data):
    """File bytes -> list of (run, source id). Raises ValueError with a message for the runner."""
    if len(data) > MAX:
        raise ValueError("That file is too large.")
    ext = name.lower().rsplit(".", 1)[-1]
    if ext not in ("fit", "tcx", "gpx", "csv"):
        raise ValueError("I can read FIT, TCX, GPX and CSV files.")
    try:
        runs = {"fit": _fit, "tcx": _tcx, "gpx": _gpx, "csv": _csv}[ext](data)
    except ValueError:
        raise
    except Exception:
        raise ValueError(f"I couldn't read that {ext.upper()} file. It may be damaged.") from None
    if not runs:
        raise ValueError("I found no runs in that file.")
    digest = hashlib.sha256(data).hexdigest()[:16]
    return [(r, f"{digest}-{i}") for i, r in enumerate(runs)]


def _local(dt):
    return dt.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")


def _build(start, t, hr, v, km, secs, name, laps=(), **extra):
    beats = [h for h in hr if h]
    run = {"start": start, "name": name, "km": round(km, 2) or None, "secs": round(secs) or None, "avg_hr": round(sum(beats) / len(beats)) if beats else None,
           "max_hr": max(beats) if beats else None, "laps": list(laps), **extra}
    run.update(from_streams(t, hr, v) if beats else {})
    if run.get("series") and secs >= 2400:
        run["decoupling"] = calc.halves_drift(run["series"])
    return run


def _fit(data):
    try:
        from garmin_fit_sdk import Decoder, Stream
    except ImportError:
        raise ValueError("FIT files need Garmin's own library, which isn't installed here. The README shows how to add it. TCX, GPX and CSV work without it.") from None
    with tempfile.NamedTemporaryFile(suffix=".fit") as f:
        f.write(data)
        f.flush()
        stream = Stream.from_file(f.name)
        if not Decoder(stream).is_fit():
            raise ValueError("That isn't a FIT file.")
        msgs, _ = Decoder(stream).read()
    s = (msgs.get("session_mesgs") or [{}])[0]
    if s.get("sport") not in ("running", None):
        raise ValueError(f"That file is a {s.get('sport')} activity, not a run.")
    rec = [r for r in msgs.get("record_mesgs") or [] if r.get("timestamp")]
    t0 = s.get("start_time") or rec[0]["timestamp"]
    laps = [{"type": "WORK" if str(l.get("intensity")) in ("active", "interval") and len(msgs["lap_mesgs"]) > 2 else "RECOVERY", "secs": round(l.get("total_timer_time") or 0),
             "km": round((l.get("total_distance") or 0) / 1000, 3), "avg_hr": l.get("avg_heart_rate"), "max_hr": l.get("max_heart_rate"),
             "pace": calc.pace(l.get("total_timer_time"), (l.get("total_distance") or 0) / 1000)} for l in msgs.get("lap_mesgs") or []]
    return [_build(_local(t0), [(r["timestamp"] - t0).total_seconds() for r in rec], [r.get("heart_rate") for r in rec], [r.get("enhanced_speed") or r.get("speed") for r in rec],
                   (s.get("total_distance") or 0) / 1000, s.get("total_timer_time") or 0, "Imported run", laps, elev=s.get("total_ascent"), cadence=s.get("avg_running_cadence") or s.get("avg_cadence"))]


def _xml(data):
    if b"<!DOCTYPE" in data[:4000].upper() or b"<!ENTITY" in data.upper():
        raise ValueError("That file contains things a workout file shouldn't, so I didn't open it.")
    root = ET.fromstring(data)
    for e in root.iter():
        e.tag = e.tag.rsplit("}", 1)[-1]
    return root


_when = lambda s: datetime.fromisoformat(s.strip().replace("Z", "+00:00"))


def _tcx(data):
    out = []
    for a in _xml(data).iter("Activity"):
        if a.get("Sport") not in ("Running", None):
            continue
        num = lambda e, tag: float(x.text) if (x := e.find(tag)) is not None and x.text else 0
        laps, pts = [], []
        for l in a.iter("Lap"):
            hr = l.find("AverageHeartRateBpm/Value")
            secs, km = num(l, "TotalTimeSeconds"), num(l, "DistanceMeters") / 1000
            laps.append({"type": "RECOVERY", "secs": round(secs), "km": round(km, 3), "avg_hr": int(hr.text) if hr is not None else None, "pace": calc.pace(secs, km)})
            pts += [p for p in l.iter("Trackpoint") if p.find("Time") is not None]
        if not laps:
            continue
        t0 = _when(pts[0].find("Time").text) if pts else _when(a.find("Id").text)
        t = [(_when(p.find("Time").text) - t0).total_seconds() for p in pts]
        hr = [int(h.text) if (h := p.find("HeartRateBpm/Value")) is not None else None for p in pts]
        dist = [num(p, "DistanceMeters") for p in pts]
        v = [None] + [(b - a_) / max(tb - ta, 1) if b > a_ else None for a_, b, ta, tb in zip(dist, dist[1:], t, t[1:])]
        out.append(_build(_local(t0), t, hr, v, sum(l["km"] for l in laps), sum(l["secs"] for l in laps), "Imported run", laps))
    return out


def _gpx(data):
    out = []
    for trk in _xml(data).iter("trk"):
        pts = [p for p in trk.iter("trkpt") if p.find("time") is not None]
        if len(pts) < 2:
            continue
        t0 = _when(pts[0].find("time").text)
        t = [(_when(p.find("time").text) - t0).total_seconds() for p in pts]
        hr = [next((int(float(e.text)) for e in p.iter("hr") if e.text), None) for p in pts]
        xy = [(math.radians(float(p.get("lat"))), math.radians(float(p.get("lon")))) for p in pts]
        hav = lambda a, b: 12742 * math.asin(math.sqrt(math.sin((b[0] - a[0]) / 2) ** 2 + math.cos(a[0]) * math.cos(b[0]) * math.sin((b[1] - a[1]) / 2) ** 2))
        step = [hav(a, b) for a, b in zip(xy, xy[1:])]
        v = [None] + [1000 * d / max(tb - ta, 1) for d, ta, tb in zip(step, t, t[1:])]
        moving = sum(tb - ta for ta, tb in zip(t, t[1:]) if tb - ta < 30)
        out.append(_build(_local(t0), t, hr, v, sum(step), moving, (trk.findtext("name") or "Imported run")[:80]))
    return out


COLS = {"start": ("start", "date", "datetime", "activity date"), "km": ("km", "distance", "distance (km)", "distance_km"), "minutes": ("minutes", "duration", "time", "moving time", "duration_min"),
        "avg_hr": ("avg_hr", "avg hr", "average heart rate", "average hr"), "max_hr": ("max_hr", "max hr", "max heart rate"), "name": ("name", "title", "session", "activity name")}


def _csv(data):
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    out = []
    for r in rows:
        low = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        f = {k: next((low[n] for n in names if low.get(n)), None) for k, names in COLS.items()}
        if not f["start"] or not (f["km"] or f["minutes"]):
            continue
        m = re.match(r"\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d)?)?", f["start"])
        if not m:
            raise ValueError("Dates in the CSV must look like 2030-05-15 or 2030-05-15 07:30.")
        start = m[0].replace(" ", "T")
        mins = f["minutes"]
        secs = sum(float(x) * u for x, u in zip(reversed(mins.split(":")), (1, 60, 3600))) if mins and ":" in mins else float(mins) * 60 if mins else None
        num = lambda x: float(x.replace(",", ".")) if x else None
        out.append({"start": start if "T" in start else start + "T12:00:00", "name": (f["name"] or "Imported run")[:80], "km": num(f["km"]), "secs": secs and round(secs), "avg_hr": num(f["avg_hr"]), "max_hr": num(f["max_hr"])})
    return out
