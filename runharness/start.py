"""From one sentence to a plan: what the runner wants, what is still missing, a preview, and their yes.

The state lives in the store under "start", so closing the app loses nothing. Code reads the words first. A brain helps only
when code can't tell what the goal is, and later to personalise the plan inside the limits.
"""
import re
from datetime import date

from . import calc, life, plan, planner, prompts, rules
from .brain import BrainError
from .calc import D, add_days, monday
from .plan import WD

NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
MON = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
DAY = re.compile(r"\b(mon|tue|wed|thu|fri|sat|sun)(?:s|nes|rs|r|ur)?(?:day)?s?\b", re.I)
NONE = re.compile(r"^\W*(?:no|none|nope|nothing|never|not really|n/?a)\b", re.I)
KINDS = (("comeback", r"\bcom(?:e|ing) ?back\b|\bget(?:ting)? back (?:in)?to\b|\breturn(?:ing)? (?:to|after)\b|\bafter (?:a|an|my|some) (?:\w+ )?(?:break|injury|illness|layoff)\b|\bhaven['’]?t run (?:in|for|since)\b|\bmonths? off\b|\bweeks? off\b"),
         ("recover", r"\brecover(?:y|ing)?\b|\bjust (?:ran|finished|did|raced)\b|\b(?:ran|finished|did|raced) (?:a|an|my|the)\b.*\b(?:ago|yesterday|last (?:week|weekend|\w+day))\b"),
         ("maintain", r"\bkeep (?:me |my )?(?:fit|fitness|in shape|ticking)|\bstay(?:ing)? (?:fit|in shape)\b|\bmaint(?:ain|enance)\w*|\bhold (?:my |on to )?(?:my )?(?:fitness|shape)\b"),
         ("start", r"\bnever run\b|\bstart(?:ing)? (?:to (?:run|jog)|running|jogging|from (?:zero|scratch|nothing))|\bbeginner\b|\bcouch\b|\blearn(?:ing)? to run\b|\bget into running\b|\bzero running\b|\bnew to running\b|\bcan['’]?t run\b|\bnot a runner\b"))
FOCUS = (("speed", r"\bfast(?:er)?\b|\bspeed\b|\bquick(?:er)?\b"), ("endurance", r"\blonger\b|\bfurther\b|\bfarther\b|\bendurance\b|\bstamina\b"),
         ("habit", r"\bhabit\b|\broutine\b|\bregular(?:ly)?\b|\bconsisten\w+"), ("variety", r"\bvariety\b|\bbored\b|\bmix\b|\bfun\b|\bdifferent\b"))
AVOID = {"intervals": ("intervals", "tenk", "sub_t"), "interval": ("intervals", "tenk", "sub_t"), "track": ("intervals", "tenk"), "speedwork": ("intervals", "tenk"), "speed work": ("intervals", "tenk"),
         "hills": ("hills",), "hill": ("hills",), "tempo": ("tempo",), "tempos": ("tempo",)}
CLEAR = {"heart": r"\bheart (?:condition|problem|disease|attack|surgery|murmur|failure|defect|issue)|\barrhythmi\w+|\batrial\b|\bpacemaker\b|\bangina\b|\bcardiac\b|\bcardiomyopathy\b",
         "birth": r"\bpregnan\w+|\bpost-?partum\b|\bpost-?natal\b|\bg[ai]ve birth\b|\bhad a baby\b|\bnew ?born\b|\bc-?section\b|\bexpecting a baby\b",
         "injury": r"\b(?:i am|i['’]?m|currently|still|got) injured\b|\bstress fracture\b|\btorn\b|\bhurts\b|\bis (?:sore|injured|swollen)\b",
         "metabolic": r"\bdiabet\w+|\bkidney (?:disease|failure|problems?|condition)\b|\bdialysis\b"}
KIN = r"(?:dad|mum|mom|father|mother|parents?|brother|sister|wife|husband|partner|girlfriend|boyfriend|sons?|daughters?|kids?|child|children|family|friends?|grand\w+)"
OTHERS = rf"\b(?:pregnant |injured )?{KIN}\b(?:(?!\b(?:and|but|i|my)\b)[^.;,!?\n])*|[^.;,!?\n]*\bin (?:my|the|our) family\b|\b(?:prevent|avoid|risk of)\w*\b(?! (?:another|more)\b)[^.;,!?\n]*|\bdiabetes uk\b|\bfor diabetes\b"  # about somebody else. The health question still asks
OWN_BIRTH = r"\bpregnan\w+|(?<!\bwe )(?<!\bwe just )\bhad a baby\b|\bg[ai]ve birth\b|\b(?:i am|i['’]?m) expecting a baby\b|\bpost-?(?:partum|natal)\b|\bc-?section\b"  # "a newborn" alone may be a parent short of time
AGE = r"\b(?:i am|i['’]?m) (?:only |just )?(\d{1,2})(?=\W*$|[.,;!](?!\d)| (?:and|but|so|with|now|turning|this year|years of age|at school|in school)\b|[ -]?y(?:ea)?rs?[ -]old\b| ?y/?o\b)"
TRAINING = (r"\balready (?:training|in training|on a plan)\b|(?<!not )(?<!n['’]t )\bbeen training (?:for|since)\b|\bweek \d+ of (?:my|the|a|\d)|\b\d+ weeks? in(?:to (?:my|the|a) (?:[\w-]+ ){0,3}(?:plan|training|block|build)\b|\W*$)|"
            r"\b(?:halfway|middle of) (?:through )?(?:my|the|a) (?:[\w-]+ ){0,3}(?:plan|training|block|build)\b|\bcontinue my (?:[\w-]+ ){0,3}(?:plan|training)\b")
NOTHING = r"\W*(?:no|none|nope|nothing(?: really)?|never|not really|n/?a|skip)\W*"
STRENGTH = r"strength|\bgym\b|weights|\blift|pilates"
CLEARANCE = {"heart": ("Let's get you cleared first.", "With a heart condition or symptoms like chest pain, fainting or dizziness, a doctor has to look at it before you train. Ask what kind of exercise is safe for you, and how hard. Your answers stay here until then."),
             "metabolic": ("Let's get you cleared first.", "Running can be a good idea with diabetes or kidney disease, but it can change what your body and your medicine need. Ask your doctor how hard you can go and what to watch for. Your answers stay here until then."),
             "birth": ("Let's get you cleared first.", "Running asks a lot of a body that is pregnant or has recently given birth. Most guidance says to wait at least 12 weeks after birth, and to see a doctor, midwife or pelvic-health physio before you run. Your answers stay here until then."),
             "injury": ("Heal first, then we build.", "A plan on top of an injury makes it worse. Ask a doctor or physio when you can run again, and what to watch out for. Your answers stay here until then.")}
HEALTH = {"None of these": None, "Heart condition, chest pain, fainting or dizziness": "heart", "Diabetes or kidney disease": "metabolic", "I'm injured right now": "injury", "Pregnant, or gave birth recently": "birth", "An old injury that comes back": "old", "I'm under 18": "young"}


# ---------------------------------------------------------------- reading
def days_in(text):
    if re.search(r"\b(?:every ?day|all days|any ?day|daily)\b", text, re.I):
        return list(WD)
    found = {m.lower()[:3] for m in DAY.findall(text)}
    found |= {"sat", "sun"} if re.search(r"\bweekends?\b", text, re.I) else set()
    return [d for d in WD if d.lower() in found]


def distance_in(t):
    for pat, km in ((r"\bhalf(?:[ -]?marathon)?\b(?! an hour)|\b21(?:\.1)? ?k", 21.1), (r"\bmarathon\b|\b42(?:\.2)? ?k", 42.2), (r"\b10 ?k(?:m|ilomet\w+)?\b|\bten ?k\b", 10), (r"\b5 ?k(?:m|ilomet\w+)?\b|\bfive ?k\b|\bpark ?run\b", 5), (r"\b10[ -]?mile", 16.1)):
        if re.search(pat, t):
            return km
    m = re.search(r"\b(\d{1,2}(?:\.\d+)?) ?(k|km|miles?|mi)\b(?=[^.]*\brace\b)", t)
    return round(float(m[1]) * (1.609 if m[2].startswith("mi") else 1), 1) if m and 3 <= float(m[1]) <= 42.2 else None


def date_in(t, today):
    """(date, month): an exact day, or only a month to ask about."""
    if m := re.search(r"\b\d{4}-\d\d-\d\d\b", t):
        try:
            return date.fromisoformat(m[0]).isoformat(), None
        except ValueError:
            return None, None
    now = D(today)

    def on(day, month, year=None):
        for y in ([int(year)] if year else [now.year, now.year + 1]):
            try:
                d = date(y, month, day)
            except ValueError:
                return None
            if year or d >= now:
                return d.isoformat()
    m = re.search(r"(?<![\d./])(?!24/7\b)(\d{1,2})(?:/(\d{1,2})(?:/(\d{4}))?|\.(\d{1,2})\.(\d{4}))(?![\d/])", t)  # 18/04/2027, 21.02.2027. Asked about when day and month could be swapped
    if m and (a := int(m[1])) and (b := int(m[2] or m[4])) and (a > 12) != (b > 12) and (d := on(max(a, b), min(a, b), m[3] or m[5])):
        return d, None
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? {MON}\b\.?,?(?: (\d{{4}}))?", t) or None
    if m and (d := on(int(m[1]), MONTHS.index(m[2][:3]) + 1, m[3])):
        return d, None
    m = re.search(rf"\b{MON}\.? (\d{{1,2}})(?:st|nd|rd|th)?\b(?!\d)(?:,? (\d{{4}}))?", t)
    if m and (d := on(int(m[2]), MONTHS.index(m[1][:3]) + 1, m[3])):
        return d, None
    if m := re.search(r"\bin (\d{1,2}|two|three|four|five|six|seven|a) (week|month)s?\b", t):
        n = 1 if m[1] == "a" else NUM.get(m[1]) or int(m[1])
        return add_days(monday(add_days(today, 7 * n if m[2] == "week" else 30 * n)), 6), None
    if m := re.search(rf"\b(?:in|by|until|till|this|next|early|late|mid|end of) {MON}\b", t):
        i = MONTHS.index(m[1][:3]) + 1
        y = now.year + (i < now.month or i == now.month and now.day > 20)
        return None, f"{y}-{i:02d}"
    if m := re.search(r"\b(spring|summer|autumn|fall|winter|christmas|new year)\b", t):
        i = {"spring": 3, "summer": 6, "autumn": 9, "fall": 9, "winter": 12, "christmas": 12, "new year": 1}[m[1]]
        return None, f"{now.year + (i <= now.month)}-{i:02d}"
    return None, None


def minutes_in(t):
    """How long, in minutes: "45", "1h15", "1:15", "half an hour", "an hour and a half". None when it doesn't say."""
    t = re.sub(r"\b(one|two|three|four|five|six|seven)\b", lambda m: str(NUM[m[1]]), t)
    if re.search(r"\bhalf an hour\b|\bhalf hour\b", t):
        return 30
    if m := re.search(r"\b(\d):([0-5]\d)\b|\b(\d) ?h(?:ours?|rs?)?(?: and)? ?([0-5]\d)\b", t):
        return int(m[1] or m[3]) * 60 + int(m[2] or m[4])
    if m := re.search(r"\b(\d+(?:\.\d+)?|an?) ?(?:hours?|hrs?|h)\b( and a half)?", t):
        return round((1 if m[1][0] == "a" else float(m[1])) * 60) + 30 * bool(m[2])
    if re.search(r"\bsec(?:ond)?s?\b", t):
        return 0
    if m := re.search(r"\b(\d{1,3})\b(?! ?(?:k|km|mi|miles?|m|met\w+)\b)", t):
        return int(m[1])
    return 1 if re.search(r"\ba min(?:ute)?\b", t) else None


def time_in(t, km):
    """A finish time in seconds. "4:00" is hours for a marathon and minutes for a 5K."""
    if m := re.search(r"\bfrom (\d{2,3})(?::\d\d)?(?: ?min\w*)? to (\d{2,3})(?::(\d\d))?\b", t):  # "from 28 to 25": the second one is the goal
        secs = int(m[2]) * 60 + int(m[3] or 0)
    elif m := re.search(r"\b(\d{1,2}):(\d\d)(?::(\d\d))?\b", t):
        a, b, c = int(m[1]), int(m[2]), m[3]
        secs = a * 3600 + b * 60 + int(c) if c else a * 3600 + b * 60 if a <= 9 and (km or 0) > 15 or a <= 1 and (km or 0) > 7 else a * 60 + b
    elif m := re.search(r"\b(?:sub|under|below|break|in)[ -]?(\d{1,3})(?: ?(min\w*|hours?|h)\b|\b(?! ?(?:k|km|weeks?|months?|days?)\b))", t):
        n = int(m[1])
        secs = n * 3600 if (m[2] or "").startswith("h") or not m[2] and n < 8 and (km or 0) > 15 else n * 60
    else:
        return None
    pace = secs / km if km else 0
    return secs if 150 <= pace <= 900 else None


def read(text, today):
    """What code can tell from the runner's own words: (goal, details). Anything unclear is left out and asked later."""
    t, g, d = " " + text.lower().strip() + " ", {}, {}
    if m := re.search(r"\b(\d{1,3}(?:\.\d+)?) ?(k|km|kilomet\w+|mi|miles?) ?(?:a|per|each|every|/) ?(?:week|wk)\b", t):
        d["km"] = round(float(m[1]) * (1.609 if m[2].startswith("mi") else 1), 1)
        t = t.replace(m[0], " ")
    if re.search(r"\bmiles?\b", t + (m[0] if m else "")):
        d["units"] = "mi"
    if m := re.search(r"\b(\d|two|three|four|five|six|seven) ?(?:days?|times|runs?|x) ?(?:a|per|each|/)? ?(?:week|wk)\b|\b(\d) days\b", t):
        n = m[1] or m[2]
        d["n_days"] = NUM.get(n) or int(n)
    if days := days_in(t):
        d["days"] = days
    if m := re.search(r"\bhate|\bdon['’]?t like|\bdislike|\bnot a fan of|\bcan['’]?t stand|\bavoid|\bbored (?:by|of|with)|\bno\b|\bwithout\b|\b(?:intervals?|track|speed ?work|hills?|tempos?) (?:\w+ )?(?:bores?|boring)\b", t):
        kinds = [x for w in re.findall(r"\b(intervals?|track|speed ?work|hills?|tempos?)\b", t[m.start():]) for x in AVOID.get(w, AVOID.get(w.replace(" ", ""), ()))]
        if kinds:
            d["avoid"] = list(dict.fromkeys(kinds))
    if m := re.search(r"\b(flat|treadmill|trails?|hilly)\b", t):
        d["terrain"] = m[1].rstrip("s")
    if m := re.search(r"\b(\d{2,3}) ?min\w*\b", t):
        if re.search(rf"\b(?:have|only|max\w*|at most|up to|about) (?:only |about )?{m[1]} ?min|{m[1]} ?min\w* (?:a|per|each|every|max|at most)\b", t) and 20 <= int(m[1]) <= 180:
            d["max_min"] = int(m[1])
    if re.search(r"without (?:stopping|a break|walking)|non-?stop", t) and (distance_in(t) or 5) <= 5:
        g["kind"] = "start"
    km, kind = distance_in(t), next((k for k, pat in KINDS if re.search(pat, t)), None)
    zero = re.search(r"\b(?:never|zero|don['’]?t|do not|not) (?:\w+ )?(?:run|running)\b(?! (?:on|in|at|before|after|more|less|for|with|when|every|than|fast|far|well|today|this|mon|tue|wed|thu|fri|sat|sun))", t) and True
    g["kind"] = g.get("kind") or kind or ("race" if km else None)
    if g["kind"] == "start":
        km = 5 if not km or km <= 5 else km
        if km > 5:
            g["kind"] = "race"
        zero = True
    if zero and g["kind"] == "race" and km <= 5:  # someone who never ran and dreams of a 5K starts running, whatever they call it
        g["kind"] = "start"
    if km:
        g["km"] = km
    if zero:
        d.setdefault("km", 0)
    day, month = date_in(t, today)
    if day or month:
        g.update({"date": day} if day else {"month": month})
    focus = next((f for f, pat in FOCUS if re.search(pat, t)), None)
    if not g["kind"] and (focus or re.search(r"\bfit(?:ter|ness)?\b|\bshape\b|\bhealth\w*|\bno race\b|\bweight\b|\brun(?:ning)? more\b", t)):
        g["kind"] = "general"
    if g["kind"] == "general" and focus:
        g["focus"] = focus
    if g["kind"] == "recover":  # that race is behind them
        g.pop("month", None)
        if g.get("date", "") > today:
            g["date"] = add_days(g["date"], -364)
        if m := re.search(r"\b(a|one|two|three|four|\d) weeks? ago\b|\blast week\b", t):
            g["date"] = add_days(monday(today), -7 * (1 if m[1] in (None, "a", "one") else NUM.get(m[1]) or int(m[1])) + 6)
        elif m := re.search(r"\byesterday\b|\btoday\b|\b(?:last|this|on) (mon|tue|wed|thu|fri|sat|sun)", t):
            g["date"] = add_days(today, -((D(today).weekday() - [w.lower() for w in WD].index(m[1])) % 7 or 7)) if m[1] else add_days(today, -("yesterday" in t))
    if g["kind"] == "race":
        if secs := time_in(t, km):
            g.update(secs=secs, aim="faster")
        elif re.search(r"\bfinish\b|\bfirst\b|\bjust (?:complete|run)\b", t):
            g["aim"] = "finish"
        elif focus == "speed" or re.search(r"\bpb\b|\bpr\b|\bpersonal best\b", t):
            g["aim"] = "faster"
    if g["kind"] == "maintain":
        g.pop("km", None)
        if month and not day:
            g.pop("month")
            g["until"] = month + "-01"
        elif day:
            g["until"] = g.pop("date")
    if g["kind"] == "comeback":
        g.update({"cause": c} if (c := "injury" if re.search(r"\binjur\w+|\bfracture\b|\bsurgery\b", t) else "illness" if re.search(r"\bill(?:ness)?\b|\bsick\w*|\bcovid\b|\bflu\b", t) else None) else {})
        if m := re.search(r"\b(\d{1,2}|two|three|four|five|six|a|an?other) (week|month|year)s?\b", t):
            g["weeks_off"] = (NUM.get(m[1]) or (int(m[1]) if m[1].isdigit() else 1)) * {"week": 1, "month": 4, "year": 52}[m[2]]
        if "km" in d:
            g["before_km"] = d.pop("km") or 0
    if m := re.search(r"\b(?:i am|i['’]?m|age[d:]?) (\d{1,2})\b(?! ?(?:km|k|min|weeks?|months?|days?|mi))|\b(\d{1,2})[ -]years?[ -]old\b", t):
        d["age"] = int(m[1] or m[2])
    if m := re.search(r"\b(?:because(?! of)|so that|so i can)\b([^.!?\n]{4,200})", text, re.I):  # they already said why, so it isn't asked
        d["why"] = m[1].strip(" .!")
    own = re.sub(OTHERS, "", text, flags=re.I)
    if hit := next((k for k, pat in CLEAR.items() if rules.asserted(own, pat) and not (k == "injury" and g["kind"] == "comeback")), None):
        d["clear"] = hit
    if g["kind"] == "race" and re.search(TRAINING, t):
        d["training"] = True
    return {k: v for k, v in g.items() if v is not None}, d


# ---------------------------------------------------------------- questions
km_text = lambda c, st: "About how far do you run in a normal week right now?"
Q = {  # key: (question, one line of help, ui, chips, placeholder)
    "distance": ("Which distance?", "", "chips", ["5K", "10K", "Half marathon", "Marathon"], "Or another distance"),
    "date": ("When is the race?", "No date yet? Pick when you'd like to be ready.", "date", [], ""),
    "training": ("Are you already training for it?", "Then we carry on from where you are, and don't start over.", "chips", ["Yes, I'm in the middle of it", "No, I'm starting now"], ""),
    "past": ("What did you run in the last four weeks?", "Fix anything that's wrong or missing. A rough number is fine.", "past", [], ""),
    "health": ("Does any of this apply to you?", "I ask everyone. It decides whether a plan is safe right now.", "chips", list(HEALTH), "Or in your own words"),
    "km": ("About how far do you run in a normal week right now?", "Be honest, not ambitious. A plan that starts too high is the quickest way to get hurt.", "number", ["I don't run yet", "Under 10 km", "About 15 km", "About 25 km", "About 40 km"], "Or a number"),
    "can_run": ("How long can you run without stopping?", "Slowly counts. A guess is fine.", "chips", ["Not at all yet", "About 1 minute", "About 5 minutes", "About 10 minutes", "20 minutes or more"], "Or a number of minutes"),
    "level": ("How long have you been running?", "It tells me how much your legs are used to.", "chips", ["Less than a year", "1 to 3 years", "More than 3 years"], "Or a number of years"),
    "aim": ("What would make you happy on race day?", "", "chips", ["Finishing well", "Getting faster"], "Or a time, like 52:00"),
    "best": ("Have you raced or timed yourself in the last few months?", "It gives your sessions the right pace. Without it, you go by effort.", "chips", ["No"], "Like 5K in 26:30"),
    "focus": ("What matters most to you?", "", "chips", ["Endurance", "Speed", "A steady habit", "Variety"], ""),
    "cause": ("What kept you from running?", "", "chips", ["Life got busy", "Injury", "Illness", "Lost the spark"], ""),
    "cleared": ("Has a doctor or physio said that you can run again?", "", "chips", ["Yes, I'm cleared", "Not yet"], ""),
    "weeks_off": ("How long was the break?", "", "chips", ["2 weeks", "1 month", "2 months", "Half a year", "Longer"], ""),
    "before_km": ("How far did you run in a normal week before that?", "", "number", ["Under 10 km", "About 20 km", "About 30 km", "About 50 km"], "Or a number"),
    "race_done": ("When was the race?", "", "date", [], ""),
    "days": ("Which days can you run?", "Pick every day that could work. I won't use them all if you don't need them.", "days", [], ""),
    "max_min": ("How much time do you have on a normal day?", "One run a week can take a bit longer.", "chips", ["30 minutes", "45 minutes", "1 hour", "No limit"], "Or your own, like 1h15"),
    "extras": ("Anything else I should plan around?", "Pick what fits, or say it in your own words.", "multi", ["Strength training", "I dislike intervals", "Only flat roads", "Treadmill", "Trails"], "In your own words"),
    "block": ("What usually gets in the way of running?", "Then we have an answer ready before it happens.", "chips", ["Not enough time", "Motivation", "Tiredness", "Aches and pains", "The weather", "Nothing really"], "In your own words"),
    "why": ("Why does running matter to you?", "On a hard day, I'll remind you. Skip it if you like.", "chips", ["My health", "Time for myself", "To see what I can do", "To run with others", "Skip"], "In your own words"),
    "away": ("How should I plan those days?", "", "chips", ["No running", "Easy only", "Normal"], ""),
    "strength_days": ("Which days do you do strength work?", "I keep it away from the day before your long run.", "days", [], ""),
}


def soon(c, g):
    """A race this close is one that people are often already training for."""
    return bool(g.get("km") and g.get("date")) and (D(g["date"]) - D(c.today)).days <= 7 * planner.RACE[planner.race_class(g["km"])]["usual"][1]


def needed(c, st):
    """The questions that are still open for this goal, in order."""
    g, d, k = st["goal"], st["d"], st["goal"].get("kind")
    data, km = st.get("data"), d.get("km")
    small = (km if km is not None and not data else (data or {}).get("km", 99)) < 5
    race_like = k == "race"
    ask = [("distance", k in ("race", "recover") and not g.get("km")), ("health", "health" not in d), ("cause", k == "comeback" and not g.get("cause")),
           ("cleared", k == "comeback" and g.get("cause") in ("injury", "illness") and not d.get("cleared")), ("date", race_like and not g.get("date")), ("race_done", k == "recover" and not g.get("date")),
           ("training", race_like and "training" not in d and not c.profile.get("goal") and soon(c, g)), ("past", race_like and d.get("training") and not d.get("past")),
           ("km", k in ("race", "general", "maintain", "recover") and km is None and not data), ("weeks_off", k == "comeback" and g.get("weeks_off") is None and not data), ("before_km", k == "comeback" and g.get("before_km") is None and not data),
           ("can_run", (k == "start" or small and k != "comeback") and "can_run" not in g and k != "recover"), ("level", k in ("race", "general", "maintain", "comeback") and "level" not in d and not small),
           ("focus", k == "general" and not g.get("focus") and not small), ("aim", race_like and not g.get("aim") and not small), ("best", race_like and g.get("aim") == "faster" and not small and "best" not in d and not c.profile.get("threshold_pace_secs")),
           ("days", not d.get("days")), ("max_min", "max_min" not in d), ("extras", "extras" not in d), ("away", d.get("window") and "away" not in d), ("strength_days", d.get("strength") and "strength_days" not in d), ("block", "block" not in d), ("why", "why" not in d)]
    return [q for q, open_ in ask if open_]


def answer(c, st, key, text, picked):
    """Read one answer into the state. Returns a hint when it can't be read."""
    g, d, t = st["goal"], st["d"], text.strip()
    low, nums = t.lower(), [float(x) for x in re.findall(r"\d+(?:\.\d+)?", t)]
    miles = "mi" in low.split() or "mile" in low or d.get("units") == "mi" and "km" not in low
    dist = lambda x: round(x * 1.609, 1) if miles else x
    if key == "distance":
        km = distance_in(low) or (dist(nums[0]) if nums and 3 <= dist(nums[0]) <= 42.2 else None)
        if not km:
            return "I plan for 5K up to the marathon. Which one is it?"
        g["km"] = km
    elif key in ("date", "race_done"):
        day, month = date_in(low, c.today)
        if key == "date" and month and not day:
            day = add_days(monday(month + "-15"), 6)
        ahead = day and (D(day) - D(c.today)).days
        if not day or key == "date" and not 6 <= ahead <= 550 or key == "race_done" and not -60 <= ahead <= 0:
            return "Pick a day in the next year and a half." if key == "date" else "Pick the day of the race, in the last two months."
        g["date"] = day
        g.pop("month", None)
    elif key == "training":
        d["training"] = bool(re.match(r"^\W*(?:yes|yeah|yep|i am|i['’]?m in)", low))
    elif key == "past":
        weeks = {}
        for x in picked.get("past") or []:
            km, long = (dist(float(x.get(k) or 0)) if isinstance(x.get(k) or 0, (int, float)) else -1 for k in ("km", "long"))
            if x.get("week") not in {w["week"] for w in past_weeks(c)} or not 0 <= km <= 300 or not 0 <= long <= 100:
                return "Give me the distance of each week, like 35."
            if long > km + .1:
                return "The longest run can't be longer than its week."
            weeks[x["week"]] = {"km": km, "longest_km": long or round(km * .4, 1)}
        if sum(w["km"] > 0 for w in weeks.values()) < 2:
            return "I need at least two weeks with running in them. Or go back and say that you're starting now."
        d["past"] = weeks
        st["data"] = {"km": round(sum(w["km"] for w in weeks.values()) / 4, 1)}
    elif key == "health":
        hit = HEALTH.get(t, "?")
        if hit == "?":
            own = re.sub(OTHERS, "", t, flags=re.I)  # "no, but ..." is not a no, so what they do have is read first
            hit = next((k for k, pat in CLEAR.items() if rules.asserted(own, pat)), None) or ("young" if (m := re.search(AGE, low)) and int(m[1]) < 18 else "old" if re.search(r"\bold (?:\w+ )?injury\b", low) else "injury" if rules.asserted(own, r"injur|hurt|pain|sore") else None if re.fullmatch(NOTHING, low) else "?")
        if hit == "?":
            d["told"] = t[:200]
            return "That isn't on my list, so I can't judge it. If a doctor told you to be careful with exercise, ask them first. If not, pick “None of these”. I keep what you wrote."
        if hit in CLEARANCE:
            d["clear"] = hit
        elif hit == "young":
            d["age"] = 17
        else:
            d["health"] = f"Nothing reported {c.today}" if hit is None else f"An old injury that comes back, {c.today}"
            d["injury_prone"] = hit == "old"
    elif key in ("km", "before_km"):
        v = 0 if NONE.match(t) or re.search(r"don['’]?t run", low) else 7 if "under 10" in low else dist(nums[0]) if nums else None
        if v is None or not 0 <= v <= 250:
            return "A number is enough, like 20."
        if key == "km":
            d["km"] = v
        else:
            g["before_km"] = v
    elif key == "can_run":
        n = 0 if (NONE.match(t) or "not at all" in low) and not nums else minutes_in(low)
        if n is None:
            return "A number of minutes is enough, like 3."
        g["can_run"] = n
    elif key == "level":
        since = re.search(r"\bsince (\d{4})\b", low)
        years = [D(c.today).year - int(since[1])] if since else nums or [NUM[w] for w in low.split() if w in NUM] or [1] * bool(re.search(r"\ba year\b", low))
        if not years and not re.search(r"\bnew\b|month|week", low):
            return "A rough number of years is enough, like 2."
        d["level"] = "new" if "less" in low or re.search(r"\bnew\b|week", low) or "month" in low and (not years or years[-1] < 12) else "experienced" if "more than 3" in low or "month" not in low and years[-1] > 3 or years[-1] > 36 else "regular"
    elif key == "aim":
        secs = time_in(low, g.get("km"))
        if not secs and not re.search(r"finish|fast|time|pb|pr\b", low):
            return "Finishing well, getting faster, or a time like 52:00?"
        g.pop("secs", None)
        g.update({"secs": secs, "aim": "faster"} if secs else {"aim": "finish" if "finish" in low else "faster"})
    elif key == "best":
        km = distance_in(low)
        secs = km and time_in(low.replace(" in ", " "), km)
        if not secs and not NONE.match(t):
            return "Give me the distance and the time, like 5K in 26:30. Or say no."
        d["best"] = {"km": km, "secs": secs} if secs else None
    elif key == "focus":
        g["focus"] = next((f for f, pat in FOCUS if re.search(pat, low)), None) or "endurance"
    elif key == "cause":
        g["cause"] = "injury" if "injur" in low else "illness" if re.search(r"ill|sick|covid|surgery", low) else "life"
    elif key == "cleared":
        if not re.match(r"^\W*(?:yes|yeah|cleared|i['’]?m cleared)", low):
            d["clear"] = "injury"
        else:
            d["cleared"] = c.today
    elif key == "weeks_off":
        n = nums[0] if nums else None
        g["weeks_off"] = int(n * (4 if "month" in low else 52 if "year" in low else 1)) if n else 26 if "half" in low else 52
    elif key in ("days", "strength_days"):
        days = [x for x in WD if x in (picked.get("days") or [])] or days_in(t)
        if key == "strength_days":
            long = d["long_day"]
            d[key] = [x for x in days if (WD.index(x) + 1) % 7 != WD.index(long)]
        elif len(days) < 2:
            return "Pick at least two days."
        else:
            d["days"] = days
            d["long_day"] = picked.get("long_day") if picked.get("long_day") in days else next((x for x in ("Sun", "Sat") if x in days), days[-1])
    elif key in ("why", "block"):
        d[key] = "" if not t or re.fullmatch(NOTHING, low) else t[:200]
        if (m := re.search(AGE, low)) and int(m[1]) < 18:
            d["age"] = 17
    elif key == "max_min":
        n = None if re.search(r"\bno limit\b|\bunlimited\b", low) else minutes_in(low) or 0
        if n is not None and n < 20:
            return "Give me a time of at least 20 minutes, like 45 or 1h15."
        d["max_min"] = n
    elif key == "extras":
        _, more = read(t, c.today)
        gym = [x for x in re.split(r"[.;,\n]| and (?=i\b|i['’]|my\b|on (?:holiday|vacation))", low) if re.search(STRENGTH, x)]
        d["strength"] = bool(gym)
        d.pop("strength_days", None), d.pop("window", None), d.pop("away", None)
        if (on := days_in(" ".join(gym))) and on == days_in(low) and d.get("long_day") and all((WD.index(x) + 1) % 7 != WD.index(d["long_day"]) for x in on):
            d["strength_days"] = on  # they said which days, so it isn't asked
        if re.search(life.AWAY_WORDS, low) and (w := life.window(low, c.today)) and w[1] >= c.today and (D(w[1]) - D(w[0])).days <= 60:
            d["window"] = list(w)
        d["avoid"] = list(dict.fromkeys((d.get("avoid") or []) + more.get("avoid", []) + (["intervals", "tenk", "sub_t"] if "dislike intervals" in low else [])))
        d["terrain"] = more.get("terrain") or d.get("terrain") or ""
        d["extras"] = t[:300]
    elif key == "away":
        d["away"] = [] if "normal" in low else [{"from": d["window"][0], "to": d["window"][1], "mode": "easy" if "easy" in low else "none"}]
    healed = g.get("kind") == "comeback" and d.get("cleared") and not re.search(r"\bhurts\b|\binjured\b|\bis (?:sore|swollen)\b", low)  # cleared for this one already
    if key in ("why", "block", "extras") and (hit := read(t, c.today)[1].get("clear")) and f"({hit})" not in str(d.get("health")) \
            and not (hit == "injury" and healed) and (hit != "birth" or re.search(OWN_BIRTH, re.sub(OTHERS, "", low))):
        d["clear"] = hit  # the same words stop a plan in the first sentence


def past_weeks(c):
    """The last four finished weeks as the data shows them, oldest first."""
    seen, m = c.weeks(), monday(c.today)
    return [{"week": k, "km": (seen.get(k) or {}).get("km") or 0, "long": (seen.get(k) or {}).get("longest_km") or 0} for i in (4, 3, 2, 1) for k in [add_days(m, -7 * i)]]


# ---------------------------------------------------------------- the state machine
def fresh(c):
    """A new start. What is already known about this runner is not asked again."""
    p, saved, d = c.profile, c.s.get("profile", {}), {}
    if p["onboarded"]:
        d = {k: saved.get(k) for k in ("days", "long_day", "max_min", "avoid", "terrain", "strength_days", "injury_prone", "level", "best", "why", "block") if k in saved}
        d.update(extras=saved.get("extras") or "", units=p["units"])  # health is asked again for every new plan: it can change
        d.setdefault("max_min", None)
    base = planner.baseline(c.weeks(), c.today, life.first_monday(c), p.get("easy_pace_secs") or 390)
    return {"screen": "goal", "goal": {}, "d": d, "path": [], "data": {"km": base["km"], "usual": base["usual_km"], "off": base["off_weeks"]} if base["source"] == "data" else None, "dials": {"volume": 0, "difficulty": 0}, "switch": p["onboarded"]}


def begin(c):
    if c.hub() and not c.s.runs():
        c.sync()
        c.busy = None
    c.s.set("start", fresh(c))


def step(c, b):
    """One tap or one sentence. Every way through the start screens comes in here."""
    st = c.s.get("start") or fresh(c)
    st.pop("hint", None)
    text = str(b.get("say") or b.get("answer") or "").strip()[:1000]
    if text and (hits := [] if text in HEALTH else rules.red_flags(text)):  # before anything else, and never through a brain
        c.s.set("start", {**st, "screen": st["screen"]})
        c.s.say("me", text)
        return c.medical_stop(text, hits)
    if b.get("units") in ("km", "mi"):
        st["d"]["units"] = b["units"]
        if c.profile["onboarded"]:
            c.s.set("profile", {**c.s.get("profile", {}), "units": b["units"]})
    elif b.get("restart"):
        old, st = st, fresh(c)
        if b.get("keep"):  # their sentence comes back to be changed
            st["said"] = old.get("said")
            st["d"].update({k: v for k, v in old["d"].items() if k == "units"})
    elif b.get("back"):
        st = back(c, st)
    elif b.get("cleared") and st["screen"] == "clearance":
        what = st["d"].pop("clear")
        st["d"].update(health=f"Cleared by a professional, {c.today} ({what})", **({"cleared": c.today} if what != "metabolic" else {}), injury_prone=what != "metabolic" or bool(st["d"].get("injury_prone")))
        go_on(c, st)
    elif b.get("pick") or st["screen"] == "goal" and text:
        g, d = read(text, c.today) if text else ({"kind": b["pick"]}, {})
        if b.get("pick") in planner.GOALS:
            g = {**g, "kind": b["pick"]}
        if not g.get("kind"):
            g, d = ask_brain(c, text, g, d)
        if not g.get("kind"):
            c.s.set("start", {**st, "said": text, "hint": "I plan up to the marathon, so not an ultra yet. A marathon or general training could be a good base for one." if re.search(r"\bultra|\b(?:5\d|[6-9]\d|1\d\d) ?(?:k|km|miles?)\b", text.lower()) else "I want to get this right. Which of these comes closest?"})
            return
        st.update(goal=g, path=[], said=text, saved=dict(st["d"]))
        st["d"] = {**st["d"], **d}
        if d.get("days") and len(d["days"]) >= 2:
            st["d"]["long_day"] = next((x for x in ("Sun", "Sat") if x in d["days"]), d["days"][-1])
        else:
            st["d"]["days"] = st["saved"].get("days")
        go_on(c, st)
    elif st["screen"] == "question" and ("answer" in b or b.get("days") is not None or b.get("past") is not None):
        key = st["key"]
        before = {"goal": dict(st["goal"]), "d": dict(st["d"]), "data": st.get("data")}
        if hint := answer(c, st, key, text, b):
            st["hint"] = hint
        else:
            st["path"].append({"key": key, **before})
            go_on(c, st)
    elif b.get("choose") in ("better", "other") and st["screen"] == "declined" and (o := (st.get("result") or {}).get(b["choose"])):
        if o.get("field") == "days":
            st["d"].pop("days", None)
        else:
            st["goal"] = {**o["goal"]}
            if o["goal"]["kind"] == "start":
                st["goal"].setdefault("can_run", 0)
        st["dials"], st["tune"] = {"volume": 0, "difficulty": 0}, None
        go_on(c, st)
    elif b.get("choose") == "anyway" and st["screen"] == "declined" and (st.get("result") or {}).get("can"):  # the runner's own yes, after reading the risk
        st["path"].append({"key": None, "goal": dict(st["goal"]), "d": dict(st["d"])})
        st["goal"] = {**st["goal"], "anyway": True}
        go_on(c, st)
    elif b.get("choose") == "training" and st["screen"] == "declined" and st["goal"].get("kind") == "race":
        st["path"].append({"key": None, "goal": dict(st["goal"]), "d": dict(st["d"])})
        st["d"] = {**st["d"], "training": True}
        go_on(c, st)
    elif isinstance(b.get("peak"), dict) and st["screen"] == "preview":
        far = 1.609 if st["d"].get("units") == "mi" else 1
        km, long = (round(v * far, 1) if isinstance(v := b["peak"].get(k), (int, float)) and v > 0 else None for k in ("km", "long"))
        if km and not 5 <= km <= 250 or long and not 3 <= long <= 60 or km and long and long > km:
            st["hint"] = "Pick a week from 5 to 250 km, and a longest run of at most 60 km that fits into it."
        else:
            want = {"km": km, "long": long, "sure": bool(b["peak"].get("sure"))}
            r = make(c, {**st, "peak": want})
            if r["ok"] and r.get("short") and not want["sure"]:
                st["ask"] = {**life.too_steep(r), "km": km, "long": long}
            elif r["ok"]:
                st.update(peak=want, result=r, ask=None, note=None, kept="Your own numbers are in. " + (f"This is as far as it goes with your days and your time: {', and '.join(f'{v[1]:.0f} km ' + ('a week' if k == 'km' else 'for the longest run') for k, v in r['short'].items())}. " if r.get("short") else ""))
            else:
                st["hint"] = r["why"]
    elif b.get("peak") is False:
        st["ask"] = None
    elif isinstance(b.get("dials"), dict) and st["screen"] == "preview":
        new = {k: max(-2, min(2, int(b["dials"].get(k, st["dials"][k])))) for k in ("volume", "difficulty")}
        r = make(c, {**st, "dials": new})
        if r["ok"]:
            top = lambda x: max(w["km"] for w in x["weeks"])
            if new["volume"] > st["dials"]["volume"] and top(r) <= top(st["result"]) + .3:
                st["hint"] = "Your days and the time you have are the limit here, so this adds no distance." if r["profile"].get("max_min") or len(r["profile"]["days"]) < 5 else "The safe limit is reached, so this adds no distance."
            st.update(dials=new, result=r)
        else:
            st["hint"] = r["why"]
    c.s.set("start", st)


def back(c, st):
    if st["screen"] in ("clearance", "adults") and not (st["path"] and st["path"][-1]["key"]):
        st["d"].pop("clear", None), st["d"].pop("age", None)
        return ask_next(c, st)
    if st["path"]:
        last = st["path"].pop()
        if not last["key"]:  # back from "do it anyway"
            st.update(goal=last["goal"], d=last["d"], tune=None, note=None, kept=None, peak=None, ask=None)
            go_on(c, st)
            return st
        st.update(goal=last["goal"], d=last["d"], screen="question", key=last["key"], data=last.get("data", st.get("data")), result=None, tune=None, note=None, kept=None, peak=None, ask=None)
        return st
    return {**fresh(c), "said": st.get("said")}


def ask_next(c, st):
    todo = needed(c, st)
    if todo:
        st.update(screen="question", key=todo[0], left=len(todo))
    return st


def go_on(c, st):
    """After every answer: stop for clearance, ask what is missing, or show the plan."""
    d = st["d"]
    if (d.get("age") or 30) < 18:
        st["screen"] = "adults"
    elif d.get("clear"):
        st["screen"] = "clearance"
    elif needed(c, st):
        ask_next(c, st)
    else:
        r = make(c, st)
        st.update(result=r, screen="preview" if r["ok"] else "declined")


def ask_brain(c, text, g, d):
    """Only when code can't tell what the runner wants. Everything it returns is read again by code."""
    try:
        r = c.think("Reading what you want", prompts.GOAL, prompts.GOAL_TASK, {"message": text, "today": c.today})
    except BrainError:
        return g, d
    finally:
        c.busy = None
    if r["kind"] in planner.GOALS:
        g = {**g, "kind": r["kind"], **({"focus": r["focus"]} if r["kind"] == "general" and r["focus"] in planner.FOCUS else {}), **({"km": 5} if r["kind"] == "start" else {})}
        if r["kind"] == "race" and r["race_km"] and 3 <= r["race_km"] <= 42.3:
            g["km"] = r["race_km"]
        d["avoid"] = list(dict.fromkeys((d.get("avoid") or []) + [k for w in r["dislikes"] for k in AVOID.get(w, ())]))
    return g, d


# ---------------------------------------------------------------- from answers to a plan
def profile_of(c, st):
    p, g, d = c.profile, dict(st["goal"]), st["d"]
    out = {**p, "goal": g, "onboarded": True, "dials": st["dials"], **{k: d[k] for k in ("days", "long_day", "max_min", "avoid", "terrain", "strength_days", "injury_prone", "health", "units", "level", "best", "why", "block") if d.get(k) is not None or k == "max_min"}}
    out["extras"] = " / ".join(x for x in (d.get("told"), d.get("extras")) if x)
    if d.get("away"):
        out["away"] = [a for a in p.get("away") or [] if a["to"] < d["window"][0] or a["from"] > d["window"][1]] + d["away"]
    small = g["kind"] == "start" or (d.get("km") if d.get("km") is not None else 99) < 5
    if small and not st.get("data"):
        out["level"] = "starting"
    if not p["onboarded"]:
        hub = {}
        try:
            hub = c.hub().thresholds() if c.hub() else {}
        except Exception:
            pass  # only a convenience: without it, sessions go by effort
        if hub.get("lthr"):
            out.update(lthr=hub["lthr"], max_hr=hub.get("max_hr") or round(hub["lthr"] / .9), thresholds_from="Intervals.icu")
        if hub.get("threshold_pace_secs"):
            out["threshold_pace_secs"] = hub["threshold_pace_secs"]
    if not p["easy_pace_secs"] and len(seen := sorted(r["secs"] / r["km"] for r in c.s.runs(add_days(c.today, -42)) if (r.get("km") or 0) >= 2 and r.get("secs"))) >= 4 and g["kind"] != "start":
        out.update(easy_pace_secs=round(seen[len(seen) // 2]), pace_from="your recent runs")  # the middle one: most running is easy
    if d.get("best"):
        thr = round(3600 / (d["best"]["km"] * (3600 / d["best"]["secs"]) ** (1 / 1.06)))
        out.update(threshold_pace_secs=thr, pace_from=f"your {planner.race_name(d['best']['km'])} in {planner.clock(d['best']['secs'])}", easy_pace_secs=out.get("easy_pace_secs") or round(thr / .78))
    elif not out.get("easy_pace_secs") and out.get("threshold_pace_secs"):
        out["easy_pace_secs"] = round(out["threshold_pace_secs"] / .78)
    if not out.get("easy_pace_secs"):
        out["pace_from"] = "estimated"
    return out


def make(c, st, tune=None):
    """The plan for these answers: built in code, judged in code. `tune` is what a brain asked for, and it has to pass the same judge."""
    p, start, want = profile_of(c, st), life.first_monday(c), st.get("peak") or {}
    g, d = p["goal"], st["d"]
    p.update(peak_km=want.get("km"), peak_long=want.get("long"), targets={}, **({"peak_sure": True} if want.get("sure") else {}))
    trained = d.get("training") and g["kind"] == "race"
    base = life.base(c, start, p, said=d.get("km") if g["kind"] != "comeback" else None, past=d.get("past") if trained else None, mid=trained)
    if g["kind"] == "comeback" and base["source"] != "data":
        u, off = g["before_km"], g.get("weeks_off") or 4  # what they told me about the time before the break
        base.update(usual_km=u, km=round(u * .5, 1), longest_km=0, history={add_days(start, -7 * i): {"km": u, "minutes": round(u * (p.get("easy_pace_secs") or 390) / 60), "hard_min": 0} for i in range(off + 1, off + 9)})
    elif g["kind"] == "comeback":
        g["weeks_off"], g["before_km"] = g.get("weeks_off") or max(base["off_weeks"], 1), g.get("before_km") or base["usual_km"]
    if g["kind"] == "maintain":
        g["anchor_km"] = g.get("anchor_km") or round(max(base["km"], 6), 1)
    if g["kind"] == "recover" and base["source"] != "data":
        base.update(usual_km=d.get("km") or 15, history={add_days(start, -7): {"km": d.get("km") or 15, "minutes": (d.get("km") or 15) * 6.5, "hard_min": 0}})
    g["since"], index = start, 0
    if trained:  # a plan of the usual length, joined where it would be by now
        g.update(trained=True, first=start)
        g["since"], index = planner.joined_at(g, start)
    r = planner.propose(p, base, start, c.limits, tune=tune if tune is not None else st.get("tune"), first_index=index, new=True)
    return {**r, "start": start, "first": base["source"], "km": base["km"]}


def personalise(c):
    """Let the brain shape the plan inside the limits and explain it. If it fails or breaks one, the code-built plan stays."""
    st = c.s.get("start") or {}
    if st.get("screen") != "preview" or st.get("note") or not (st.get("result") or {}).get("ok"):
        return
    r, seen = st["result"], {}
    p = r["profile"]
    near = lambda a, b: planner.far(plan.WD.index(a), plan.WD.index(b)) == 1
    most = planner.most_hard(planner.ready(p))
    free = [d for d in p["days"] if d != p["long_day"] and not near(d, p["long_day"])]
    allowed = [[d] for d in free] * bool(most) + [[a, b] for i, a in enumerate(free) for b in free[i + 1:] if not near(a, b)] * (most > 1)
    facts = {"today": c.today, "goal": planner.goal_line(r["goal"]), "in_their_words": st.get("said"), "runner": {k: p.get(k) for k in ("level", "days", "long_day", "max_min", "avoid", "terrain", "strength_days", "injury_prone", "why", "block", "extras", "away")}, "starts_from_km": r["km"],
             "reasons": r["why"], "weeks": [{"week": i + 1, "phase": w["phase"], "km": w["km"], "minutes": w["minutes"], "long_run_min": w["long_min"], "lighter": w["down"], "sessions": [s["title"] for s in w["sessions"]]} for i, w in enumerate(r["weeks"])],
             "limits": {"weekly_increase_pct": c.limits["week_up_normal"], "most_hard_days_a_week": most, "hard_days_must_be_one_of": allowed, "easy_running_at_least_pct": planner.easy_floor(p, "Build")}}

    def check(d):
        from .coach import ungrounded
        tune = {k: v for k, v in {"km": d["weekly_km"], "hard_days": d["hard_days"], "use": d["use"]}.items() if v}
        if set(d["hard_days"]) - set(p["days"]):
            made = {"ok": False, "why": "Hard sessions can only be on days they can run."}
        elif any(near(a, b) or near(a, p["long_day"]) for a in d["hard_days"] for b in d["hard_days"]):
            made = {"ok": False, "why": "Hard days can't be back to back, or right next to the long run."}
        else:
            made = make(c, st, tune) if tune else r
        if made["ok"] and sum(w["km"] for w in made["weeks"]) < .85 * sum(w["km"] for w in r["weeks"]):
            made = {"ok": False, "why": "It drops too much of the running this goal needs."}
        if not made["ok"]:
            seen["why"] = made["why"]
            return f"That plan breaks a limit. {made['why']} Change less, or leave the lists empty."
        if not d["note"].strip() or len(d["note"]) > 600:
            return "note must have 2 to 4 short sentences."
        if bad := ungrounded([d["note"]], [facts, [(w["km"], w["minutes"], w["long_min"]) for w in made["weeks"]]]):
            return f"These numbers are not in FACTS: {', '.join(dict.fromkeys(bad))}. Leave them out."
        seen.update(made=made, tune=tune)

    try:
        d = c.think("Your coach is looking at the plan", prompts.PLAN, prompts.PLAN_TASK, facts, check)
        new = {"result": seen["made"], "tune": seen["tune"], "note": d["note"].strip(), "by": "brain"}
    except BrainError as e:
        new = {"by": "limits", "note": None, "kept": f"Your AI's version broke a limit ({seen['why'][0].lower() + seen['why'][1:].rstrip('.')}), so this plan comes straight from the limits." if seen.get("why") else None if e.kind == "none" else "Your AI didn't answer, so this plan comes straight from the limits."}
    now = c.s.get("start") or {}
    if now.get("screen") == "preview" and now.get("goal") == st["goal"] and now.get("dials") == st["dials"] and now.get("peak") == st.get("peak"):  # the runner may have moved on meanwhile
        c.s.set("start", {**now, **new})


def accept(c):
    """The runner's yes. Everything is saved here, and only here."""
    st = c.s.get("start") or {}
    r = st.get("result") or {}
    if st.get("screen") != "preview" or not r.get("ok"):
        return {"ok": False, "why": "There is no plan to accept yet."}
    if c.s.get("hold") or c.s.get("pain_hold"):
        return {"ok": False, "why": "Training is stopped right now. That comes first."}
    if st["d"].get("past") and st["d"].get("training"):
        seen = c.weeks()
        if life.first_monday(c) > monday(c.today):
            c.s.set("joined", life.joined(c, st["d"]["past"]))
        c.s.set("past", {**c.s.get("past", {}), **{k: {**w, "seen": (seen.get(k) or {}).get("km") or 0} for k, w in st["d"]["past"].items()}})
    life.install(c, {**r["profile"], "start_km": st["d"].get("km") or r["km"]}, r["weeks"], f"New goal: {planner.goal_line(r['goal'])}")
    c.s.set("start", None)
    c.set_flow(None)
    first = c.next_session()
    hidden = any(s["origin"] == "calendar" and s["status"] == "dropped" and s.get("why") == "your RunHarness plan covers this day" for s in c.s.sessions(c.today, "9999"))
    c.say(f"Your plan is ready: {planner.goal_line(r['goal'])}. {c.next_line(first)}" + (" Workouts from another plan are still on your calendar. I hide them here so nothing counts twice, and you can delete them there." if hidden else ""), kind="note")
    return {"ok": True}


# ---------------------------------------------------------------- what the screens show
GOAL_CARDS = [("start", "Start running", "From walking to a first 5K"), ("race", "Train for a race", "5K, 10K, half or marathon"), ("general", "Get fitter", "No race, four weeks at a time"),
              ("maintain", "Stay fit", "Hold what you have on few runs"), ("comeback", "Come back", "After a break or an injury"), ("recover", "Recover", "Easy weeks after a race")]


def view(c):
    st = c.s.get("start") or fresh(c)
    out = {"screen": "stop" if c.s.get("hold") else st["screen"], "line": planner.goal_line(st["goal"]) if st["goal"].get("kind") and (st["goal"].get("km") or st["goal"]["kind"] not in ("race",)) else None, "hint": st.get("hint"), "said": st.get("said"),
           "units": st["d"].get("units") or c.profile["units"], "back": st["screen"] != "goal", "switch": st.get("switch"), "stop": (c.s.get("hold") or {}).get("what")}
    if out["screen"] == "goal":
        out["goals"] = [{"kind": k, "label": a, "text": b} for k, a, b in GOAL_CARDS]
        out["examples"] = ["10K in spring, 3 days a week", "I want to get faster but I hate intervals", "Keep me fit until summer"]
    elif out["screen"] == "question":
        k = st["key"]
        text, help_, ui, chips, hold = Q[k]
        done = len(st["path"])
        if k == "date" and st["goal"].get("month"):
            text = f"Which day in {date.fromisoformat(st['goal']['month'] + '-01'):%B}?"
        if k == "away":
            text = f"{life.span(*st['d']['window'])}: how should I plan those days?"
        if k == "days" and st["d"].get("n_days"):
            text = f"Which {st['d']['n_days']} days suit you?"
        if k == "extras" and st["goal"]["kind"] == "start":  # no words that a beginner has to look up
            chips = [x for x in chips if x != "I dislike intervals"]
        if k == "can_run" and st["goal"]["kind"] != "start":
            text = "How long can you run without stopping right now?"
        out["question"] = {"key": k, "text": text, "help": help_, "ui": ui, "chips": chips, "placeholder": hold, "month": st["goal"].get("month"), "days": suggested(st) if k == "days" else [], "long": k == "days" and st["goal"]["kind"] != "start"}
        if k == "past":
            state = (c.s.get("sync", {}).get("intervals") or {})
            told = st["d"].get("past") or {}
            seen, said = past_weeks(c), st["d"].get("km")
            if said and not told and not any(w["km"] for w in seen):  # they gave a number already. It is a start, and theirs to correct
                seen = [{**w, "km": said} for w in seen]
                out["question"]["told"] = f"You said about {said:g} km a week, so I put that in. Change the weeks that were different."
            out["question"].update(past=[{**w, **({"km": told[w["week"]]["km"], "long": told[w["week"]]["longest_km"]} if w["week"] in told else {})} for w in seen], linked=bool(c.hub()), missing=state.get("note") or "")
        out["step"] = [done + 1, done + len(needed(c, st))]
    elif out["screen"] in ("clearance", "adults"):
        title, text = CLEARANCE[st["d"]["clear"]] if out["screen"] == "clearance" else ("RunHarness is for adults for now.", "Growing bodies need a different plan than I can make. A coach at a local club is a much better start.")
        out["clearance"] = {"title": title, "text": text, "can_continue": out["screen"] == "clearance"}
    elif out["screen"] == "declined":
        r = st["result"]
        out["declined"] = {"why": r["why"], "risk": r.get("risk"), "can": bool(r.get("can")), "training": st["goal"].get("kind") == "race" and not st["d"].get("training") and not (r.get("target") and st["goal"]["km"] < 30), "goal": planner.goal_line(st["goal"]), **{k: r.get(k) and {x: r[k].get(x) for x in ("label", "why")} for k in ("better", "other")}}
    elif out["screen"] == "preview":
        out["plan"] = preview(c, st)
    return out


def avoided(d):
    """The kinds of session they don't want, in words."""
    return [name for name, k in (("intervals", "intervals"), ("hills", "hills"), ("tempo runs", "tempo")) if k in (d.get("avoid") or [])]


def suggested(st):
    n = st["d"].get("n_days") or 3
    return {2: ["Wed", "Sun"], 3: ["Tue", "Thu", "Sun"], 4: ["Tue", "Thu", "Sat", "Sun"], 5: ["Mon", "Tue", "Thu", "Sat", "Sun"], 6: ["Mon", "Tue", "Wed", "Thu", "Sat", "Sun"], 7: WD}.get(n, ["Tue", "Thu", "Sun"])


def preview(c, st):
    r = st["result"]
    ws, g = r["weeks"], r["goal"]
    normal = [w for w in ws if not w["down"] and not w["race"] and w["sessions"]] or ws
    typical = normal[0] if g["kind"] in ("start", "recover", "comeback") else normal[min(len(normal) - 1, len(normal) // 2)]
    long = max(normal, key=lambda w: w["long_min"])
    top = max(normal, key=lambda w: w["km"])
    minutes = g["kind"] == "start"
    old = c.profile if st.get("switch") else None
    d = st["d"]
    words = r["profile"].get("extras")
    used = [f"Strength on {', '.join(d.get('strength_days') or [])}"] * bool(d.get("strength_days")) + [f"{life.span(a['from'], a['to'])}: {life.AWAY[a['mode']]}" for a in d.get("away") or []] + [f"No {' or '.join(avoided(d))}"] * bool(avoided(d)) + [f"Mostly {d.get('terrain')}"] * bool(d.get("terrain"))
    return {"line": planner.goal_line(g), "told": {"words": words, "used": used} if words else None, "why": r["why"], "answer": life.if_then(st["d"].get("block")), "note": st.get("note"), "kept": st.get("kept"), "by": st.get("by"), "metric": "minutes" if minutes else "km", "starts": planner.long_name(r["start"]), "rolling": g["kind"] in ("general", "maintain"),
            "weeks": [{k: w.get(k) for k in ("week", "phase", "km", "minutes", "long_km", "long_min", "down", "race", "off")} for w in ws],
            "typical": {"n": ws.index(typical) + 1, "km": typical["km"], "minutes": typical["minutes"], "days": [{"day": WD[i], "items": [{"title": s["title"], "kind": s["kind"], "minutes": s["minutes"], "km": s["km"], "hard": rules.is_hard(s), "purpose": s["note"], "feel": s.get("feel")} for s in typical["sessions"] if s["date"] == add_days(typical["week"], i)]} for i in range(7)]},
            "longest": {"km": long["long_km"], "minutes": long["long_min"], "week": ws.index(long) + 1}, "biggest": {"km": top["km"], "minutes": top["minutes"], "week": ws.index(top) + 1},
            "ask": st.get("ask"), "peak": {"km": (st.get("peak") or {}).get("km") or round(top["km"]), "long_km": (st.get("peak") or {}).get("long") or round(long["long_km"])},
            "dials": st["dials"], "range": r.get("range"), "before_after": life.compare_goal(c, old, r) if old else None}
