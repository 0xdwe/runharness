"""SQLite storage. Small JSON documents, one table per kind of thing. Also the one place where runs are deduplicated."""
import json
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path

SCHEMA = """
create table if not exists kv(k text primary key, v text not null);
create table if not exists runs(id text primary key, start text not null, data text not null);
create table if not exists run_sources(source text, source_id text, run_id text, primary key(source, source_id));
create table if not exists feedback(run_id text primary key, data text not null);
create table if not exists debriefs(run_id text primary key, brain text, created text, data text not null);
create table if not exists sessions(id text primary key, date text not null, data text not null);
create table if not exists proposals(id text primary key, status text not null, created text, data text not null);
create table if not exists wellness(date text primary key, data text not null);
create table if not exists signs(date text, sign text, words text, primary key(date, sign));
create table if not exists messages(id integer primary key autoincrement, ts text, role text, text text, meta text);
create table if not exists docs(id text primary key, title text, author text, url text, added text, text text);
create virtual table if not exists chunks using fts5(doc_id unindexed, body, tokenize='porter unicode61');
create table if not exists notes(id text primary key, kind text, created text, data text);
"""
now = lambda: datetime.now().isoformat(timespec="seconds")
new_id = lambda: uuid.uuid4().hex[:12]


class Store:
    def __init__(self, path):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma journal_mode=wal")
        self.db.executescript(SCHEMA)
        if path != ":memory:":
            Path(path).chmod(0o600)

    def q(self, sql, *args):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    # --- key/value: profile, limits, flow, holds, settings
    def get(self, k, default=None):
        r = self.q("select v from kv where k=?", k)
        return json.loads(r[0]["v"]) if r else default

    def set(self, k, v):
        self.q("insert into kv values(?,?) on conflict(k) do update set v=excluded.v", k, json.dumps(v))

    # --- runs
    def runs(self, since="0", until="9"):
        return [json.loads(r["data"]) for r in self.q("select data from runs where start>=? and start<? order by start", since, until + "~")]

    def run(self, run_id):
        r = self.q("select data from runs where id=?", run_id)
        return json.loads(r[0]["data"]) if r else None

    def put_run(self, run):
        self.q("insert into runs values(?,?,?) on conflict(id) do update set start=excluded.start, data=excluded.data",
               run["id"], run["start"], json.dumps(run))
        return run

    def add_run(self, run, source, source_id):
        """Store a run once, whatever it arrives from. Returns (run, 'new' | 'merged' | 'known')."""
        with self.lock:
            seen = self.q("select run_id from run_sources where source=? and source_id=?", source, str(source_id))
            match = self.run(seen[0]["run_id"]) if seen else next((r for r in self.runs(run["start"][:10], run["start"][:10]) if same_run(r, run)), None)
            state = "known" if seen else "merged" if match else "new"
            if match:
                # The hub's numbers win over a file's; anything the first copy lacked is filled in
                a, b = (run, match) if seen or match.get("placeholder") or source == "intervals" else (match, run)
                merged = {**b, **{k: v for k, v in a.items() if v not in (None, [], {}, "")}, "id": match["id"]}
                merged.pop("placeholder", None)
                run = merged
            else:
                run = {**run, "id": new_id()}
            run["sources"] = sorted(set((match or {}).get("sources", [])) | {source})
            self.put_run(run)
            self.q("insert or ignore into run_sources values(?,?,?)", source, str(source_id), run["id"])
            return run, state

    # --- feedback, debriefs
    def feedback(self, run_id):
        r = self.q("select data from feedback where run_id=?", run_id)
        return json.loads(r[0]["data"]) if r else None

    def put_feedback(self, run_id, fb):
        self.q("insert into feedback values(?,?) on conflict(run_id) do update set data=excluded.data", run_id, json.dumps(fb))

    def debrief(self, run_id):
        r = self.q("select * from debriefs where run_id=?", run_id)
        return {**json.loads(r[0]["data"]), "brain": r[0]["brain"], "created": r[0]["created"]} if r else None

    def put_debrief(self, run_id, brain, data):
        self.q("insert into debriefs values(?,?,?,?) on conflict(run_id) do update set brain=excluded.brain, created=excluded.created, data=excluded.data",
               run_id, brain, now(), json.dumps(data))

    # --- planned sessions
    def sessions(self, since="0", until="9"):
        return [json.loads(r["data"]) for r in self.q("select data from sessions where date>=? and date<? order by date, id", since, until + "~")]

    def session(self, sid):
        r = self.q("select data from sessions where id=?", sid)
        return json.loads(r[0]["data"]) if r else None

    def put_session(self, s):
        self.q("insert into sessions values(?,?,?) on conflict(id) do update set date=excluded.date, data=excluded.data", s["id"], s["date"], json.dumps(s))
        return s

    def del_session(self, sid):
        self.q("delete from sessions where id=?", sid)

    # --- proposals
    def proposals(self, status=None):
        rows = self.q("select * from proposals order by created desc, rowid desc")
        return [{**json.loads(r["data"]), "id": r["id"], "status": r["status"], "created": r["created"]} for r in rows if status in (None, r["status"])]

    def proposal(self, pid):
        return next((p for p in self.proposals() if p["id"] == pid), None)

    def put_proposal(self, p):
        p = {"id": new_id(), "status": "pending", "created": now(), **p}
        self.q("insert into proposals values(?,?,?,?) on conflict(id) do update set status=excluded.status, data=excluded.data",
               p["id"], p["status"], p["created"], json.dumps({k: v for k, v in p.items() if k not in ("id", "status", "created")}))
        return p

    # --- wellness: one row per day, fields filled from whichever source has them
    def wellness(self, since="0"):
        return [json.loads(r["data"]) for r in self.q("select data from wellness where date>=? order by date", since)]

    def add_wellness(self, day, fields, source):
        with self.lock:
            r = self.q("select data from wellness where date=?", day)
            row = json.loads(r[0]["data"]) if r else {"date": day, "src": {}}
            for k, v in fields.items():
                # COROS measures sleep, HRV and resting HR itself, so it wins over a copy that came through the hub
                if v is not None and not (row["src"].get(k) == "coros" and source != "coros"):
                    row[k], row["src"][k] = v, source
            self.q("insert into wellness values(?,?) on conflict(date) do update set data=excluded.data", day, json.dumps(row))

    # --- overtraining signs
    def add_sign(self, day, sign, words):
        self.q("insert or ignore into signs values(?,?,?)", day, sign, words)

    def signs(self, since):
        out = {}
        for r in self.q("select * from signs where date>=?", since):
            out.setdefault(r["date"], set()).add(r["sign"])
        return out

    # --- chat
    def say(self, role, text, **meta):
        with self.lock:
            cur = self.db.execute("insert into messages(ts,role,text,meta) values(?,?,?,?)", (now(), role, text, json.dumps(meta)))
            return {"id": cur.lastrowid, "ts": now(), "role": role, "text": text, "meta": meta}

    def messages(self, after=0, limit=80):
        rows = self.q("select * from (select * from messages where id>? order by id desc limit ?) order by id", after, limit)
        return [{**dict(r), "meta": json.loads(r["meta"])} for r in rows]

    # --- the runner's own sources
    def add_doc(self, title, text, author="", url=""):
        did = new_id()
        self.q("insert into docs values(?,?,?,?,?,?)", did, title, author, url, now(), text)
        for c in chunk(text):
            self.q("insert into chunks values(?,?)", did, c)
        return did

    def docs(self):
        return [dict(r) for r in self.q("select id,title,author,url,added,length(text) as size from docs order by added desc")]

    def del_doc(self, did):
        self.q("delete from docs where id=?", did)
        self.q("delete from chunks where doc_id=?", did)

    def search(self, query, limit=6):
        terms = [t for t in "".join(c if c.isalnum() else " " for c in query).split() if len(t) > 2 and t.lower() not in STOP]
        if not terms:
            return []
        match = " OR ".join(f'"{t}"' for t in terms[:12])
        rows = self.q("select doc_id, body, rank from chunks where chunks match ? order by rank limit ?", match, limit)
        titles = {d["id"]: d for d in self.docs()}
        return [{"doc_id": r["doc_id"], "title": titles[r["doc_id"]]["title"], "author": titles[r["doc_id"]]["author"], "text": r["body"]}
                for r in rows if r["doc_id"] in titles]

    # --- reviews, race plans, season outlines
    def add_note(self, kind, data):
        nid = new_id()
        self.q("insert into notes values(?,?,?,?)", nid, kind, now(), json.dumps(data))
        return nid

    def notes(self, kind):
        return [{**json.loads(r["data"]), "id": r["id"], "created": r["created"]} for r in self.q("select * from notes where kind=? order by created desc, rowid desc", kind)]


STOP = set("the and for are was what how why when should does did can with that this from have has you your about into they them will would could run running runs".split())


def chunk(text, size=900):
    out, buf = [], ""
    for para in text.replace("\r", "").split("\n\n"):
        while len(para) > size:
            cut = para.rfind(". ", 0, size) + 1 or size
            out.append(para[:cut].strip())
            para = para[cut:]
        if len(buf) + len(para) > size:
            out.append(buf.strip())
            buf = ""
        buf += para + "\n\n"
    return [c for c in out + [buf.strip()] if c]


def same_run(a, b):
    """The same run seen by two sources: starts within 5 minutes and is about as long. A bare placeholder matches its day."""
    if a.get("placeholder"):
        return a["start"][:10] == b["start"][:10]
    gap = abs((datetime.fromisoformat(a["start"][:19]) - datetime.fromisoformat(b["start"][:19])).total_seconds())
    if gap > 300:
        return False
    near = lambda x, y, tol: x and y and abs(x - y) <= tol * max(x, y)
    return bool(near(a.get("km"), b.get("km"), 0.05) or near(a.get("secs"), b.get("secs"), 0.1))
