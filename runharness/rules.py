"""Coaching limits. Code raises flags with evidence; a brain may explain a flag but never add, clear or soften one."""
import re
from datetime import date

from . import calc
from .calc import D, add_days, bpm, monday, pace, pct_change
from .workout import HARD_KINDS, RUN_KINDS, SHORT_REP_SECS, is_hard

# key: (default, min, max, label). Editable in Settings inside these bounds. Red flags are not a setting.
LIMITS = {
    "week_up_normal": (10, 0, 15, "Weekly km and time: normal increase, %"),
    "week_up_max": (15, 5, 25, "Weekly km and time: maximum increase, %"),
    "down_week_min": (20, 10, 40, "Down week: smallest cut, %"),
    "down_week_max": (30, 20, 50, "Down week: largest cut, %"),
    "down_every_min": (3, 2, 6, "Down week: at the earliest after this many weeks"),
    "down_every_max": (4, 2, 8, "Down week: at the latest after this many weeks"),
    "ramp_max": (5, 1, 10, "Fitness ramp per week, maximum"),
    "form_min": (-30, -60, 0, "Form as % of fitness, minimum"),
    "easy_top": (89, 80, 92, "Easy time counts up to this % LTHR"),
    "easy_cap": (85, 75, 90, "Easy runs: heart-rate cap, % LTHR"),
    "sub_t_low": (96, 90, 98, "Sub-threshold: from % LTHR"),
    "sub_t_high": (98, 94, 100, "Sub-threshold: cap, % LTHR"),
    "kick_pct": (3, 1, 10, "Last rep faster than the rep before by this %, a kick"),
    "pain_runs": (3, 2, 5, "Same pain on this many runs in a row"),
    "pain_days_off": (2, 1, 14, "Days fully off for pain"),
    "overtraining_signs": (2, 1, 5, "Overtraining: signs at once"),
    "overtraining_days": (3, 2, 7, "Overtraining: for this many days"),
    "easy_only_days": (4, 2, 14, "Easy only for this many days"),
    "rhr_delta": (5, 3, 10, "Resting HR above baseline, bpm"),
    "monotony_max": (2, 1.2, 4, "Monotony, flag above"),
    "lt1_drift_pct": (5, 2, 8, "LT1 test: drift below this %"),
    "decoupling_max": (5, 3, 10, "Heart-rate drift in runs over 40 min, %"),
    "change_week_pct": (10, 5, 20, "Ask first when a week changes by more than this %"),
    "change_long_pct": (20, 10, 40, "Ask first when the long run is cut by more than this %"),
    "low_km": (15, 8, 25, "Below this many km a week, progress in minutes instead of %"),
    "low_up_normal": (15, 5, 25, "Very low volume: normal increase, minutes a week"),
    "low_up_max": (20, 10, 35, "Very low volume: maximum increase, minutes a week"),
    "long_max_min": (180, 90, 210, "Long run: longest time on feet, minutes"),
    "recovery_hrv_cost": (12.5, 5, 25, "Recovery score: cost of HRV at the low end of normal"),
    "recovery_rhr_cost": (12.5, 5, 25, "Recovery score: cost of resting HR at the limit above"),
    "recovery_go": (62.5, 50, 75, "Recovery score: go above"),
    "recovery_watch": (50, 25, 62.5, "Recovery score: watch above, easy at or below"),
}
DEFAULTS = {k: v[0] for k, v in LIMITS.items()}
EASY_BANDS = {"Base": (85, 92), "Build": (78, 88), "Specific": (75, 85), "Taper": (82, 90)}


def easy_band(profile, phase):
    """Marathon plans keep their phase bands. Everything else sits at 80 to 90% easy, and gentle plans can be all easy."""
    g = profile.get("goal")
    if (not g or g["kind"] == "race" and g["km"] >= 40) and phase in EASY_BANDS:
        return EASY_BANDS[phase]
    return (80, 90) if g and g["kind"] in ("race", "general", "maintain") else (80, 100)


def flag(key, level, title, evidence):
    """level: stop (act now, nothing overrides) / act (changes the plan) / block (cannot be approved) / warn / info."""
    return {"key": key, "level": level, "title": title, "evidence": evidence}


# --- Red flags: a fixed path. It runs on every piece of text the runner types, before any brain sees it. ---

RED = [
    ("chest pain or pressure", r"(?:chest|胸)(?!\s*strap)[^.;!?\n]{0,25}?\b(?:tight\w*|pain\w*|pressure|hurt\w*|heavy|heaviness|ach\w*|discomfort|squeez\w*|burn\w*|stabb\w*)"
                               r"|\b(?:tight\w*|pain\w*|pressure|discomfort|squeezing|ache|aching|stabbing|burning)\s+(?:in|across|on|around|feeling in)\s+(?:my\s+|the\s+)?(?:\w+\s+)?chest\b"
                               r"|\btight chest\b|\bangina\b|胸痛|胸悶|胸闷"),
    ("fainting", r"\bfaint(?:ed|ing|s|y)?\b(?!\s+(?:ache|pain|hint|soreness|niggle|twinge))|\bpass(?:ed|ing)? out\b|\bblack(?:ed|ing)? out\b|\bcollapsed?\b|\blost consciousness\b|暈倒|昏倒|晕倒"),
    ("dizziness", r"\bdizz\w*|\blight[- ]?headed\w*|\bwoozy\b|\bvertigo\b|\broom (?:was )?spinning\b|頭暈|头晕"),
    ("unusual breathlessness", r"\b(?:could(?:n['’]?t| not)|can(?:['’]?t|not)|unable to|struggl\w+ to|hard to)\s+(?:catch my breath|breathe)\b"
                               r"|\b(?:unusual\w*|abnormal\w*|weird\w*|strange\w*|sudden\w*|very|extreme\w*|severe\w*|really)\s+(?:short(?:ness)? of breath|breathless\w*|out of breath)"
                               r"|\bshort(?:ness)? of breath\b|\bbreathless(?:ness)? (?:at rest|on (?:an? |the )?easy|for no reason|walking)\b|\bgasping\b|喘不過氣|喘不过气|呼吸困難|呼吸困难"),
    ("palpitations", r"\bpalpitat\w*|\b(?:heart|heartbeat|pulse)\b[^.;!?\n,]{0,20}\b(?:skipp\w*|flutter\w*|irregular\w*|jump\w* around|rac(?:ed|ing) at rest|out of rhythm)"
                     r"|\birregular (?:heart\s?beat|pulse|heart rhythm)\b|\bskipped (?:a )?beats?\b|心悸|心律不整"),
]
NEG = re.compile(r"\b(?:no|not|never|without|zero|none|nor|neither|free of|didn['’]?t|did not|wasn['’]?t|isn['’]?t|don['’]?t|do not|haven['’]?t|hasn['’]?t|weren['’]?t|nothing)\b|沒有|没有|不", re.I)
SPLIT = re.compile(r"[.;!?\n]|\b(?:but|and|then|though|although|however|because|so|after|when|while|except|apart from)\b|,", re.I)


def asserted(text, pattern):
    """First match of pattern that the runner is not denying. When unsure, it counts: a false alarm is the safe error."""
    pos, prev_negated = 0, False
    parts = []
    for m in list(SPLIT.finditer(text)) + [None]:
        parts.append((text[pos:m.start() if m else len(text)], m.group(0).lower() if m else ""))
        pos = m.end() if m else pos
    for i, (seg, _) in enumerate(parts):
        neg = NEG.search(seg)
        hit = re.search(pattern, seg, re.I)
        # "no chest pain, dizziness or palpitations": a bare list item after a denial, and the list says "or"/"nor"
        tail = " ".join(s for s, _ in parts[i:])
        bare_item = prev_negated and hit and len(seg.split()) <= 5 and re.search(r"\bn?or\b", tail, re.I) and not re.search(
            r"\b(?:i|my|was|were|got|felt|had|is|feel|feels)\b", seg, re.I)
        if hit:
            if not (neg and neg.start() < hit.start()) and not bare_item:
                return hit.group(0).strip()
        prev_negated = bool(neg) or bool(bare_item) or (prev_negated and not seg.strip())
    # Symptoms that straddle a split word ("chest got heavy and tight") are still caught on the whole text
    whole = re.search(pattern, text, re.I)
    if whole and not NEG.search(text[max(0, whole.start() - 40):whole.end()]):
        return whole.group(0).strip()
    return None


def red_flags(text):
    return [{"what": name, "words": hit} for name, pat in RED if (hit := asserted(text or "", pat))]


def stop_message(hits):
    what = " and ".join(dict.fromkeys(h["what"] for h in hits))
    return ("Stop training now and see a doctor.\n\n"
            "If it is happening now, is getting worse, or comes back at rest, call your local emergency number.\n\n"
            f"You described {what}. During or after a run, that needs a medical check before you train again.\n\n"
            "I can't tell you what caused it, and I won't plan or discuss training until a doctor has cleared you. "
            "Your words are saved, so you can show them.")


# --- Pain ---

PARTS = {"shin": r"\bshins?\b|脛", "calf": r"\bcal(?:f|ves)\b", "achilles": r"\bachilles\b", "ankle": r"\bankles?\b",
         "foot": r"\b(?:foot|feet|arch|heels?|plantar)\b", "toe": r"\btoes?\b", "knee": r"\bknees?\b", "IT band": r"\bit[ -]?bands?\b|\bitbs?\b",
         "hamstring": r"\bhamstrings?\b|\bhammy\b", "quad": r"\bquads?\b", "groin": r"\bgroin\b", "hip": r"\bhips?\b",
         "glute": r"\bglutes?\b", "back": r"\b(?:lower |upper )?back\b(?! (?:to|on|in|at|from|half|home))"}
PAIN_WORD = r"\b(?:pain\w*|hurt\w*|sore|ach\w*|niggl\w*|twinge\w*|stabb\w*|sting\w*|throb\w*)\b"
SHARP = r"\b(?:sharp|stabbing|stabbed|shooting|knife\w*)\b"
WORSE = r"\b(?:got|getting|gets|became|kept getting|grew)\s+(?:a (?:bit|little) )?worse\b|\bworsen\w*|\bworse (?:as|with|every|by|towards?|near)\b"
STRIDE = (r"\blimp\w*|\bhobbl\w*|\bfavou?r(?:ed|ing)\b|\b(?:chang\w+|alter\w+|affect\w+|mess\w+ (?:up|with))\s+(?:my |the )?(?:stride|gait|form)\b"
          r"|\bcould(?:n['’]?t| not) run (?:normally|properly|straight)")
WAKING = (r"\b(?:3[1-9]|[4-9]\d)\s*min\w*\s+after\s+(?:waking|getting up|i woke)|\b(?:over|more than)\s+(?:30\s*min\w*|half an hour|an hour)\s+after\s+(?:waking|getting up)"
          r"|\bhurt\w* all morning\b|\bstill (?:hurt\w*|sore|painful)[^.;,]{0,20}(?:an hour|hours)\s+after\s+(?:waking|getting up)")
URGENT = {"sharp": ("it is sharp", SHARP), "worsening": ("it got worse during the run", WORSE),
          "stride": ("it changes your stride", STRIDE), "after_waking": ("it lasts over 30 min after waking", WAKING)}


def added(new, old):
    """The parts of a text that weren't in it before, so an entry a doctor has already cleared isn't read twice."""
    parts = lambda x: re.findall(r"[^.,;!?\n]+[.,;!?\n]*", x or "")
    norm = lambda x: x.strip(" .,;!?\n").lower()
    seen = {norm(x) for x in parts(old)}
    return "".join(x for x in parts(new) if norm(x) not in seen)


def find_part(text):
    for name, pat in PARTS.items():
        if m := re.search(pat, text or "", re.I):
            side = re.search(r"\b(left|right|both)\b(?=[^.;,]{0,25}$)", text[:m.start()], re.I) or re.search(r"\b(left|right)\b", text[m.end():m.end() + 12], re.I) or re.search(r"\b(?:on|in) (?:the|my) (left|right)\b", text, re.I)
            return name, side[1].lower() if side else None
    return None, None


def urgent_pain(text):
    """Pain descriptors in the runner's words that mean act now. Needs a pain or body-part word nearby to count."""
    about_pain = asserted(text, PAIN_WORD) or find_part(text)[0]
    return [k for k, (_, pat) in URGENT.items() if about_pain and asserted(text, pat)]


# Talking about pain that isn't there now: a question, a plan or an old story
NOT_NOW = re.compile(r"\b(?:what if|if (?:i|my|it)|would|in general|used to|last (?:year|month|season)|(?:years?|months?) ago|back in)\b", re.I)


def same_place(a, b):
    if not a.get("part") or a.get("part") != b.get("part"):
        return False
    return not (a.get("side") and b.get("side") and a["side"] != b["side"] and "both" not in (a["side"], b["side"]))


def pain_streak(history):
    """history: feedback of consecutive runs, newest first. Counts runs in a row with the same pain (tightness is separate)."""
    best = None
    for n in (history[0].get("niggles") or [] if history else []):
        if n.get("kind", "pain") != "pain":
            continue
        count = 1
        if n.get("same_spot") is not False:
            for fb in history[1:]:
                old = next((o for o in fb.get("niggles") or [] if o.get("kind", "pain") == "pain" and same_place(n, o)), None)
                if not old:
                    break
                count += 1
                if old.get("same_spot") is False:
                    break
        if not best or count > best[1]:
            best = (n, count)
    return best or (None, 0)


def place(n):
    return " ".join(x for x in (n.get("side"), n.get("part")) if x) or "that spot"


def pain_flags(history, lim):
    out = []
    for n in (history[0].get("niggles") or [] if history else []):
        why = [URGENT[k][0] for k in URGENT if n.get(k)]
        if why:
            out.append(flag("pain_urgent", "act", f"{place(n).capitalize()} pain: stop running on it",
                            f"You said {' and '.join(why)}. That doesn't wait for a third run. {lim['pain_days_off']} days fully off, then we reassess."))
    if out:
        return out
    n, count = pain_streak(history)
    if count >= lim["pain_runs"]:
        return [flag("pain_streak", "act", f"Same {place(n)} pain, {count} runs in a row",
                     f"The limit is {lim['pain_runs']}. {lim['pain_days_off']} days fully off, then we reassess.")]
    if count == lim["pain_runs"] - 1:
        return [flag("pain_watch", "warn", f"{place(n).capitalize()} pain on {count} runs in a row",
                     f"One more run with it means {lim['pain_days_off']} days off. Tell me if it turns sharp or gets worse.")]
    return []


# --- Overtraining ---

SIGNS = {
    "heavy_stairs": ("heavy legs on stairs", r"\b(?:stairs?|steps)\b[^.;\n]{0,30}\b(?:heav\w+|hard|tough|dead|lead)|\b(?:heav\w+|dead|lead\w*)\b[^.;\n]{0,30}\b(?:stairs?|steps)\b"),
    "early_waking": ("early waking", r"\b(?:wak\w+|woke|awake)(?: up)?[^.;\n]{0,20}\b(?:(?:at|around|by) (?:3|4|5)(?::\d\d)?(?:\s?am)?|too early|early|before (?:my|the) alarm)\b"),
    "low_motivation": ("low motivation", r"\b(?:no|low|zero|lost|lack\w*)\b[^.;\n]{0,12}\bmotivat\w*|\bunmotivated\b|\b(?:can['’]?t be bothered|don['’]?t (?:feel like|want to) (?:run|train|do anything))"),
    "slow_recovery": ("unusually slow recovery", r"\b(?:slow\w*|not|haven['’]?t|still not)\s+recover\w*|\brecover\w*\s+(?:slow\w*|is taking|takes? (?:ages|forever|longer))"),
}
N_DAYS = r"(\d+|two|three|four|five|six|seven|few|couple(?: of)?|several)\s+(?:days|mornings|nights)"
DAYS = re.compile(rf"\b(?:for|past|last|these)\s+(?:the\s+)?(?:(?:past|last)\s+)?(?:a\s+)?{N_DAYS}\b|\b{N_DAYS}\s+(?:now|straight|running|in a row)\b|\b(third|fourth|fifth|sixth|seventh) (?:day|morning|night)\b"
                  r"|\b(all week|every (?:day|morning) this week|this whole week)\b|\b(lately|this week|since (?:mon|tues|wednes|thurs|fri|satur|sun)day|for days|most (?:days|mornings))\b", re.I)
WORDS = {"two": 2, "couple": 2, "couple of": 2, "three": 3, "few": 3, "several": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
         "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7}


def find_signs(text):
    """[(sign, days it has lasted)] from the runner's words."""
    m = DAYS.search(text or "")
    n = 1
    if m:
        said = m[1] or m[2] or m[3] or ""
        n = 5 if m[4] else 3 if m[5] else int(said) if said.isdigit() else WORDS.get(said.lower(), 3)
    out = []
    for key, (_, pat) in SIGNS.items():
        # "no motivation" and "not recovered" carry their own negation, so match those directly
        hit = re.search(pat, text or "", re.I) if key in ("low_motivation", "slow_recovery") else asserted(text or "", pat)
        if hit:
            out.append((key, min(n, 7)))
    return out


def body_signs(wellness, day, profile, lim):
    """Signs the data shows on one day: resting HR +5 (3-day average), or HRV falling below normal."""
    w = {d["date"]: d for d in wellness}
    rows = [w.get(add_days(day, -i), {}) for i in range(3)]
    rec = calc.recovery(wellness, day, profile, lim)
    out = []
    rhr = [r["rhr"] for r in rows if r.get("rhr")]
    if len(rhr) >= 2 and rec["rhr_base"] and sum(rhr) / len(rhr) >= rec["rhr_base"] + lim["rhr_delta"]:
        out.append(("rhr_up", f"resting HR {round(sum(rhr) / len(rhr))} against a baseline of {rec['rhr_base']:g}"))
    if rec["hrv7"] and rec["hrv_low"] and rec["hrv7"] < rec["hrv_low"]:
        out.append(("hrv_down", f"7-day HRV {rec['hrv7']:g} below your normal low of {rec['hrv_low']:g}"))
    return out


def overtraining(signs_by_day, wellness, today, profile, lim):
    """Two or more signs at once on enough of the recent days means easy only."""
    need, span = lim["overtraining_days"], lim["overtraining_days"] + 1
    hits, names = 0, {}
    for i in range(span):
        day = add_days(today, -i)
        found = {s: SIGNS[s][0] for s in signs_by_day.get(day, ())} | dict(body_signs(wellness, day, profile, lim))
        if len(found) >= lim["overtraining_signs"]:
            hits += 1
            for k, v in found.items():
                names.setdefault(k, v)
    if hits >= need:
        return [flag("overtraining", "act", "Easy only for now",
                     f"{len(names)} warning signs on {hits} of the last {span} days: {', '.join(names.values())}.")]
    return []


# --- A finished run ---

def reps_of(run):
    """The work laps of a session: Intervals.icu labels them WORK; otherwise fall back to nothing rather than guess."""
    return [l for l in run.get("laps") or [] if l.get("type") == "WORK" and l.get("secs")]


def run_flags(run, session, fb, profile, lim):
    out, lthr = [], profile["lthr"]
    kind = ((session or {}).get("shape") or {}).get("at") or (session or {}).get("kind")
    reps = reps_of(run)
    cap = hr_cap(kind, profile, lim)
    short = reps and max(r["secs"] for r in reps) < SHORT_REP_SECS
    if kind in HARD_KINDS and reps and cap and not short:
        over = [r for r in reps if r.get("avg_hr") and r["avg_hr"] > cap]
        if over:
            out.append(flag("hr_cap", "warn", f"{len(over)} of {len(reps)} reps above the {cap} cap",
                            f"Rep heart rates: {' / '.join(str(round(r['avg_hr'])) for r in reps if r.get('avg_hr'))}."))
    if kind in HARD_KINDS and len(reps) >= 3 and all(r.get("km") for r in reps[-2:]):
        a, b = (r["secs"] / r["km"] for r in reps[-2:])
        if 100 * (a - b) / a >= lim["kick_pct"]:
            out.append(flag("kick", "warn", "You kicked on the last rep", f"{pace(a, 1)} then {pace(b, 1)} per km. Finish with one rep in the tank."))
    if kind in ("easy", "recovery", "long") and run.get("avg_hr") and cap and run["avg_hr"] > cap:
        out.append(flag("easy_too_hard", "warn", "Easy ran too hard", f"Average HR {round(run['avg_hr'])} against a cap of {cap}."))
    if (run.get("decoupling") or 0) > lim["decoupling_max"] and (run.get("secs") or 0) >= 2400 and kind not in HARD_KINDS:
        out.append(flag("drift", "info", f"Heart rate drifted {run['decoupling']:.1f}%",
                        f"Over {lim['decoupling_max']}% on a run this long points to fatigue, heat or a fast start."))
    if kind in ("sub_t", "tempo", "mp") and (fb.get("rpe") or 0) >= 8:
        out.append(flag("too_hard", "warn", "Harder than this session should feel", f"You called it RPE {fb['rpe']:g}. It should end with one rep in the tank, so start the first rep slower next time."))
    old = profile.get("injuries") or ""
    for n in fb.get("niggles") or []:
        if n.get("part") and find_part(old)[0] == n["part"] and same_place(n, dict(zip(("part", "side"), find_part(old)))):
            out.append(flag("old_injury", "warn", f"The {place(n)} is an old injury spot", f"You told me: {old[:160]}"))
            break
    out += data_doubts(run, lthr if hr_known(profile) else None)
    return out


def data_doubts(run, lthr):
    """Things a wrist sensor or barometer often gets wrong. These are questions, not findings."""
    out = []
    if lthr and run.get("max_hr") and run["max_hr"] > lthr * 1.12:
        out.append(flag("hr_spike", "info", f"A heart-rate peak of {round(run['max_hr'])} looks odd", "Wrist sensors spike. Did it feel that hard?"))
    if lthr and run.get("cadence") and run.get("avg_hr"):
        spm = run["cadence"] * 2 if run["cadence"] < 120 else run["cadence"]
        if abs(run["avg_hr"] - spm) <= 2 and run["avg_hr"] > lthr * 0.88:
            out.append(flag("cadence_lock", "info", "Heart rate may have locked to cadence", f"Average HR {round(run['avg_hr'])}, cadence {round(spm)}. Was the watch loose?"))
    if run.get("km") and (run.get("elev") or 0) / run["km"] > 20:
        out.append(flag("climb", "info", f"{round(run['elev'])} m of climb looks high", "Barometers invent climb. Was the route really hilly?"))
    return out


def hr_known(profile):
    from .plan import hr_known  # plan imports this module, so the one definition is fetched late
    return hr_known(profile)


def hr_cap(kind, profile, lim):
    pct = {"easy": lim["easy_cap"], "long": lim["easy_cap"], "recovery": 80, "sub_t": lim["sub_t_high"], "tempo": 95, "mp": 90,
           "test_lt1": 86, "strides": lim["easy_cap"], "hm": 96}.get(kind)
    return bpm(pct, profile["lthr"]) if pct and hr_known(profile) else None


# --- A planned week ---

def base_week(km_by_week, week, lim):
    """The week to measure growth from: last week, or the one before when last week was a planned down week."""
    last, prev = add_days(week, -7), add_days(week, -14)
    a, b = km_by_week.get(last), km_by_week.get(prev)
    if a and b and lim["down_week_min"] - 5 <= 100 * (b - a) / b <= lim["down_week_max"] + 5:
        return prev, "the week before the down week"
    return last, "last week"


# What to tell a runner who wants to go past a limit: what can go wrong, and what I'd do. It's their body and their call.
# Medical stops, pain and easy-only days are not in here: those are never up for a vote.
RISK = {"unready": "You'd probably stand at the start undertrained. The last part gets very hard, recovery takes longer, and getting injured on the way is more likely.",
        "late": "New training won't make you fitter by then, but it can leave you tired or hurt on the day.",
        "too_fast": "If you train and race at that pace, you'd probably slow down a lot in the last third, and the hard sessions would leave you more tired than fit.",
        "week_km": "Big jumps in distance are a common way to get hurt. Tendons and bones need weeks longer than your lungs do.", "week_minutes": "Big jumps in time on your feet are a common way to get hurt. Tendons and bones need weeks longer than your lungs do.",
        "week_back": "After time off, fitness comes back before your tendons do. That's when old problems return.", "both_up": "More distance and more hard running at once makes it hard to recover from either.",
        "down_week": "Without a lighter week now and then, tiredness piles up until something gives.",
        "long_spike": "One run that's much longer than your last ones is among the clearest warning signs for an injury.", "too_long": "Past three hours the damage grows faster than the benefit, and recovery takes days longer.",
        "long_twice": "Two very long runs in a row leave no time to recover from the first.", "stacked": "Hard days back to back turn two good sessions into two poor ones, and the strain adds up.",
        "before_long": "You'd start the long run on tired legs, and form slips when you're tired.", "too_many_hard": "More hard days than you can recover from makes you slower, not faster.",
        "beginner_run": "Running without breaks before your legs are used to it is a common way to get sore shins or knees, and to lose heart. The walking breaks are what makes the running add up.",
        "easy_time": "With too little easy running, tiredness builds up faster than fitness."}


def back_top(history, week, usual_km):
    """The most km for a week on the way back after time off, or None once normal steps apply again.

    After one light week 92% of usual, less after a longer break. Then steps of a quarter of usual, up to three quarters of
    it. After that, the normal %. Shares mean nothing at 8 km a week, so there it is 5 km to begin with and then 3 km more.
    """
    u, prev = usual_km, [(history.get(add_days(week, -7 * i)) or {}).get("km") or 0 for i in range(1, 13)]
    run = lambda part: next((i for i, k in enumerate(prev) if k >= part * u), 12)
    low, off = run(.8), run(.35)
    if not low:
        return None
    first = .92 if low == 1 else {1: .75, 2: .75, 3: .55, 4: .55}.get(off, .43 if off <= 8 else .36) if off else 0
    return max(min(max(first * u, 5), u) if off else first * u, min(prev[0] + max(.27 * u, 3), max(.78 * u, 6), u), prev[0] * 1.15)


def back_flags(tot, history, week, usual):
    top = back_top(history, week, usual["km"])
    if top is None or tot["km"] <= top + 0.6:
        return top and []
    return [flag("week_back", "block", "Too much, too soon after a break", f"{tot['km']:g} km, when you were used to {usual['km']:.0f} km before the break. {top:.0f} km is the most for this week.")]


def week_flags(week, sessions, history, lim, usual=None):
    """sessions: planned for that Monday week. history: {monday: {km, minutes, hard_min}} of real weeks. usual: the level before time off."""
    out = []
    sessions_all, sessions = sessions, [s for s in sessions if not s.get("main")]  # the goal race itself isn't training volume
    tot = week_totals(sessions)
    base_key, base_name = base_week({k: v["km"] for k, v in history.items()}, week, lim)
    base = history.get(base_key) or {}
    if usual and usual.get("km") and (back := back_flags(tot, history, week, usual)) is not None:
        return back + structure_flags(sessions_all)
    ups = {}
    if base.get("km") and base["km"] < lim["low_km"]:  # percentages mean nothing at 5 km a week
        prev = history.get(add_days(week, -14)) or {}
        if base["km"] < (prev.get("km") or 0) <= lim["low_km"] * 1.2:  # one lighter week between two small ones changes nothing
            base, base_name = prev, "the week before the lighter one"
        up = round(tot["minutes"] - base["minutes"])
        line = f"{tot['minutes']:g} min against {base['minutes']:g} {base_name}, {up:+d} min."
        if up > lim["low_up_max"]:
            out.append(flag("week_minutes", "block", "Too big a jump in time on feet", f"{line} The maximum is +{lim['low_up_max']:g} min at this volume."))
        elif up > lim["low_up_normal"]:
            out.append(flag("week_minutes", "warn", "A big step in time on feet", f"{line} Normal is up to +{lim['low_up_normal']:g} min."))
        return out + structure_flags(sessions_all)
    for key, unit in (("km", "km"), ("minutes", "min on feet")):
        up = ups[key] = pct_change(tot[key], base.get(key))
        if up is None:
            continue
        line = f"{tot[key]:g} {unit} against {base[key]:g}{' km' if key == 'km' else ''} {base_name}, {up:+.1f}%."
        if up > lim["week_up_max"]:
            out.append(flag(f"week_{key}", "block", f"Too big a jump in {'distance' if key == 'km' else 'time on feet'}", f"{line} The maximum is +{lim['week_up_max']:g}%."))
        elif up > lim["week_up_normal"]:
            out.append(flag(f"week_{key}", "warn", f"A big step in {'distance' if key == 'km' else 'time on feet'}", f"{line} Normal is up to +{lim['week_up_normal']:g}%."))
    if not base.get("km"):
        out.append(flag("no_base", "info", "No week to compare with", "I have no running last week, so I can't check the increase."))
    hard_up = pct_change(tot["hard_min"], base.get("hard_min"))
    if (ups["km"] or 0) > 3 and hard_up is not None and hard_up > 10:
        out.append(flag("both_up", "warn", "Volume and intensity both go up", f"Distance {ups['km']:+.0f}% and hard minutes {hard_up:+.0f}%. Raise one at a time."))
    out += down_week_flag(week, tot["km"], history, lim)
    return out + structure_flags(sessions_all)


def down_week_flag(week, km, history, lim):
    run_up, k = 0, add_days(week, -7)
    while history.get(k, {}).get("km") and run_up < 12:
        prev = history.get(add_days(k, -7), {}).get("km")
        if prev and history[k]["km"] <= prev * (1 - lim["down_week_min"] / 100 + 0.03):
            break
        run_up, k = run_up + 1, add_days(k, -7)
    last = history.get(add_days(week, -7), {}).get("km") or 0
    if run_up >= lim["down_every_max"] and km > last * (1 - lim["down_week_min"] / 100):
        return [flag("down_week", "warn", "A down week is due", f"{run_up} weeks since the last one. Cut {lim['down_week_min']:g}–{lim['down_week_max']:g}% this week.")]
    return []


def history_flags(km_by_week, season, this_week, lim):
    """What the last finished weeks did to the plan: jumps over the maximum, and lighter weeks that weren't."""
    out, keys = [], [add_days(this_week, -7 * i) for i in (1, 2, 3, 4)]
    label = lambda k: f"{D(k).day} {D(k):%B}"
    for k in keys:
        base, name = base_week(km_by_week, k, lim)
        up = pct_change(km_by_week.get(k), km_by_week.get(base))
        if up is not None and up > lim["week_up_max"]:
            out.append(flag("week_jump", "warn", f"The week of {label(k)} jumped {up:.0f}%", f"{km_by_week[base]:g} to {km_by_week[k]:g} km, against {name.replace('last week', 'the week before')}. The maximum is {lim['week_up_max']:g}%."))
    rows = {r["week"]: r for r in season or [] if r["down"]}
    if missed := [k for k in keys if k in rows and (km_by_week.get(k) or 0) > rows[k]["km"] * 1.15]:
        out.append(flag("down_missed", "warn", "A planned lighter week wasn't lighter" if len(missed) == 1 else f"{len(missed)} planned lighter weeks weren't lighter",
                        " ".join(f"Week of {label(k)}: {km_by_week[k]:g} km against {rows[k]['km']:g} km planned." for k in missed)))
    return out


def structure_flags(sessions):
    """Never two hard days in a row, and no quality or leg day before the long run."""
    by_day = {}
    for s in sessions:
        if s["kind"] != "rest" and s.get("status") not in ("dropped", "missed"):
            by_day.setdefault(s["date"], []).append(s)
    out = []
    for day, items in sorted(by_day.items()):
        nxt = by_day.get(add_days(day, 1), [])
        hard, hard2 = ([s for s in x if is_hard(s)] for x in (items, nxt))
        long2 = [s for s in nxt if s["kind"] == "long"]
        name = lambda d: date.fromisoformat(d).strftime("%A")
        if hard and hard2:
            out.append(flag("stacked", "block", "Two hard days in a row", f"{hard[0]['title']} on {name(day)}, then {hard2[0]['title']} on {name(add_days(day, 1))}."))
        if len(hard) > 1:
            out.append(flag("stacked", "block", "Two hard sessions in one day", f"{hard[0]['title']} and {hard[1]['title']} on {name(day)}."))
        if long2 and hard:
            out.append(flag("before_long", "block", "Hard session the day before the long run", f"{hard[0]['title']} on {name(day)}."))
        if long2 and any(s["kind"] == "strength" for s in items):
            out.append(flag("before_long", "block", "Leg day the day before the long run", f"Strength on {name(day)}."))
    return out


def week_totals(sessions):
    live = [s for s in sessions if s["kind"] in RUN_KINDS and s.get("status") not in ("dropped", "missed")]
    return {"km": round(sum(s.get("km") or 0 for s in live), 1), "minutes": round(sum(s.get("minutes") or 0 for s in live)),
            "hard_min": round(sum(s.get("hard_min") or 0 for s in live)), "long_km": max((s.get("km") or 0 for s in live if s["kind"] == "long"), default=0),
            "runs": len(live)}


def big_change(before, after, lim):
    """Reasons a change needs the runner's OK. before/after: all sessions of the affected week."""
    a, b = week_totals(before), week_totals(after)
    why = []
    if (p := pct_change(b["km"], a["km"])) is not None and abs(p) > lim["change_week_pct"]:
        why.append(f"weekly distance changes {p:+.0f}% ({a['km']:g} to {b['km']:g} km)")
    if a["long_km"] and (p := pct_change(b["long_km"], a["long_km"])) < -lim["change_long_pct"]:
        why.append(f"the long run is cut {abs(p):.0f}%")
    return why


def load_flags(fitness, form, ramp, lim):
    out = []
    if ramp is not None and ramp > lim["ramp_max"]:
        out.append(flag("ramp", "warn", "Fitness is climbing fast", f"{ramp:.1f} per week, and the limit is {lim['ramp_max']:g}."))
    if fitness and form is not None and (p := round(100 * form / fitness)) < lim["form_min"]:
        out.append(flag("form", "warn", "You are carrying a lot of fatigue", f"Form is {p}% of fitness. Below {lim['form_min']:g}% is high risk."))
    return out


def easy_share_flag(share, phase, lim, band=None):
    lo, hi = band or EASY_BANDS[phase]
    if share is None or lo <= share <= hi:
        return []
    if share < lo:
        return [flag("easy_share", "warn", f"Only {share}% of your time is easy", f"{phase} usually sits at {lo}–{hi}% over 3 weeks. A guide, not a law.")]
    return [flag("easy_share", "info", f"{share}% of your time is easy", f"{phase} usually sits at {lo}–{hi}% over 3 weeks. A guide, not a law.")]


def phase_of(day, race_date):
    """Season phase from weeks to race day. Without a race, it's Base."""
    if not race_date:
        return "Base"
    out = (date.fromisoformat(monday(race_date)) - date.fromisoformat(monday(day))).days // 7
    return "Taper" if 0 <= out <= 2 else "Specific" if 0 <= out <= 6 else "Build" if 0 <= out <= 11 else "Base"
