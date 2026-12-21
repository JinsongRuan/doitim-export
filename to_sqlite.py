#!/usr/bin/env python3
"""Load the JSON produced by doit_export.py into a SQLite database.

    python to_sqlite.py                 # export/ -> export/doit.db
    python to_sqlite.py --out my.db

The database is rebuilt from scratch each run. Timestamps are stored as local
time text 'YYYY-MM-DD HH:MM:SS' (NULL when unset), so SQLite date functions
work directly, e.g. strftime('%Y', completed_at). Every table keeps the
original record in a `raw` JSON column (query it with json_extract).
Text fields are HTML-unescaped; `raw` keeps the server's original.
"""
import argparse
import html
import json
import os
import sqlite3
from datetime import datetime

SCHEMA = """
CREATE TABLE contexts (
  uuid TEXT PRIMARY KEY, name TEXT, pos INTEGER, is_deleted INTEGER DEFAULT 0,
  created_at TEXT, updated_at TEXT, raw TEXT);

CREATE TABLE goals (
  uuid TEXT PRIMARY KEY, name TEXT, pos INTEGER,
  completed_at TEXT, archived_at TEXT, trashed_at TEXT,
  created_at TEXT, updated_at TEXT, raw TEXT);

CREATE TABLE projects (
  uuid TEXT PRIMARY KEY, name TEXT, status TEXT, notes TEXT,
  goal_uuid TEXT REFERENCES goals(uuid),
  context_uuid TEXT REFERENCES contexts(uuid),
  start_at TEXT, end_at TEXT, completed_at TEXT, archived_at TEXT,
  trashed_at TEXT, deleted_at TEXT, created_at TEXT, updated_at TEXT,
  pos INTEGER, raw TEXT);

CREATE TABLE tasks (
  key TEXT PRIMARY KEY,               -- uuid, or uuid_repeatNo for repeat instances
  uuid TEXT NOT NULL, repeat_no TEXT,
  title TEXT, notes TEXT,
  attribute TEXT,                     -- plan / noplan / ...
  priority INTEGER, all_day INTEGER, is_now INTEGER, hidden INTEGER,
  project_uuid TEXT REFERENCES projects(uuid),
  context_uuid TEXT REFERENCES contexts(uuid),
  goal_uuid TEXT REFERENCES goals(uuid),
  start_at TEXT, end_at TEXT, sent_at TEXT,
  completed_at TEXT, archived_at TEXT, trashed_at TEXT, deleted_at TEXT,
  created_at TEXT, updated_at TEXT,
  estimated_time INTEGER, spent_time INTEGER,
  repeater TEXT, reminders TEXT,      -- JSON
  source TEXT,                        -- client that created it
  sources TEXT,                       -- JSON: which export endpoints returned it
  pos INTEGER, raw TEXT);
CREATE INDEX tasks_project ON tasks(project_uuid);
CREATE INDEX tasks_context ON tasks(context_uuid);
CREATE INDEX tasks_completed ON tasks(completed_at);
CREATE INDEX tasks_created ON tasks(created_at);

CREATE TABLE tags (name TEXT PRIMARY KEY);
CREATE TABLE task_tags (
  task_key TEXT REFERENCES tasks(key), tag TEXT REFERENCES tags(name),
  PRIMARY KEY (task_key, tag));

CREATE TABLE subtasks (
  uuid TEXT, task_key TEXT REFERENCES tasks(key), title TEXT, pos INTEGER,
  completed_at TEXT, created_at TEXT, raw TEXT);
CREATE INDEX subtasks_task ON subtasks(task_key);

CREATE TABLE comments (
  uuid TEXT, task_key TEXT REFERENCES tasks(key), content TEXT,
  created_at TEXT, raw TEXT);
CREATE INDEX comments_task ON comments(task_key);

CREATE TABLE user (key TEXT PRIMARY KEY, value TEXT);

CREATE VIEW v_tasks AS
SELECT t.key, t.title, t.notes,
       CASE WHEN t.trashed_at IS NOT NULL THEN 'trashed'
            WHEN t.completed_at IS NOT NULL THEN 'completed'
            ELSE 'active' END AS status,
       p.name AS project, c.name AS context, g.name AS goal,
       (SELECT group_concat(tag, ', ') FROM task_tags tt WHERE tt.task_key = t.key) AS tags,
       t.priority, t.start_at, t.end_at, t.completed_at, t.created_at, t.updated_at,
       (SELECT count(*) FROM subtasks s WHERE s.task_key = t.key) AS n_subtasks,
       (SELECT count(*) FROM comments m WHERE m.task_key = t.key) AS n_comments
FROM tasks t
LEFT JOIN projects p ON p.uuid = t.project_uuid
LEFT JOIN contexts c ON c.uuid = t.context_uuid
LEFT JOIN goals g ON g.uuid = t.goal_uuid;

CREATE VIEW v_projects AS
SELECT p.uuid, p.name, p.status, g.name AS goal, p.created_at, p.completed_at,
       count(t.key) AS n_tasks,
       sum(t.completed_at IS NOT NULL) AS n_completed
FROM projects p
LEFT JOIN goals g ON g.uuid = p.goal_uuid
LEFT JOIN tasks t ON t.project_uuid = p.uuid
GROUP BY p.uuid;
"""


def ts(v):
    """Epoch ms -> local 'YYYY-MM-DD HH:MM:SS'; 0/None -> None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        return None
    return datetime.fromtimestamp(v / 1000).strftime("%Y-%m-%d %H:%M:%S")


def js(v):
    return json.dumps(v, ensure_ascii=False) if v not in (None, "", [], {}) else None


def h(v):
    """The web app stores some text HTML-escaped (&amp; &gt; &quot;); undo it."""
    return html.unescape(v) if isinstance(v, str) else v


def b(v):
    return None if v is None else int(bool(v))


def load(src, name, default=None):
    p = os.path.join(src, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def task_key(t):
    return f"{t['uuid']}_{t['repeat_no']}" if t.get("repeat_no") else t["uuid"]


def build(src, out):
    tasks = load(src, "tasks.json", [])
    projects = load(src, "projects.json", [])
    goals = load(src, "goals.json", [])
    contexts = load(src, "contexts.json", [])
    user = load(src, "user.json", {})

    if os.path.exists(out):
        os.remove(out)
    db = sqlite3.connect(out)
    db.executescript(SCHEMA)

    db.executemany("INSERT INTO contexts VALUES (?,?,?,?,?,?,?)", [
        (c["uuid"], h(c.get("name")), c.get("pos"), b(c.get("deleted")),
         ts(c.get("created")), ts(c.get("updated")), js(c)) for c in contexts])
    db.executemany("INSERT INTO goals VALUES (?,?,?,?,?,?,?,?,?)", [
        (g["uuid"], h(g.get("name") or g.get("title")), g.get("pos"),
         ts(g.get("completed")), ts(g.get("archived")), ts(g.get("trashed")),
         ts(g.get("created")), ts(g.get("updated")), js(g)) for g in goals])
    db.executemany("INSERT INTO projects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
        (p["uuid"], h(p.get("name") or p.get("title")), p.get("status"), h(p.get("notes")),
         p.get("goal"), p.get("context"),
         ts(p.get("start_at")), ts(p.get("end_at")), ts(p.get("completed")),
         ts(p.get("archived")), ts(p.get("trashed")), ts(p.get("deleted")),
         ts(p.get("created")), ts(p.get("updated")), p.get("pos"), js(p))
        for p in projects])

    # Referenced but no longer returned by the server (deleted): add placeholders
    # so joins and foreign keys stay consistent.
    for table, field in (("contexts", "context"), ("projects", "project"),
                         ("goals", "goal")):
        known = {r[0] for r in db.execute(f"SELECT uuid FROM {table}")}
        missing = {t[field] for t in tasks + projects if t.get(field)} - known
        for u in sorted(missing):
            if table == "contexts":
                db.execute("INSERT INTO contexts (uuid, name, is_deleted) VALUES (?,?,1)",
                           (u, "(已删除的情境)"))
            else:
                db.execute(f"INSERT INTO {table} (uuid, name) VALUES (?,?)",
                           (u, "(已删除)"))
        if missing:
            print(f"  {table}: {len(missing)} placeholder(s) for deleted items")

    rows, tag_rows, sub_rows, com_rows = [], set(), [], []
    for t in tasks:
        k = task_key(t)
        rows.append((
            k, t["uuid"], t.get("repeat_no"), h(t.get("title")), h(t.get("notes")),
            t.get("attribute"), t.get("priority"), b(t.get("all_day")),
            b(t.get("now")), b(t.get("hidden")),
            t.get("project"), t.get("context"), t.get("goal"),
            ts(t.get("start_at")), ts(t.get("end_at")), ts(t.get("sent_at")),
            ts(t.get("completed")), ts(t.get("archived")), ts(t.get("trashed")),
            ts(t.get("deleted")), ts(t.get("created")), ts(t.get("updated")),
            t.get("estimated_time"), t.get("spent_time"),
            js(t.get("repeater")), js(t.get("reminders")), t.get("source"),
            js(t.get("_sources")), t.get("pos"), js(t)))
        for tag in t.get("tags") or []:
            name = h(tag.get("name") if isinstance(tag, dict) else str(tag))
            tag_rows.add((k, name))
        # comments/subtasks exist only after `doit_export.py export --details`
        for s in t.get("subtasks") or []:
            sub_rows.append((s.get("uuid"), k, h(s.get("title")), s.get("pos"),
                             ts(s.get("completed")), ts(s.get("created")), js(s)))
        for c in t.get("comments") or []:
            com_rows.append((c.get("uuid"), k,
                             h(c.get("content") or c.get("text") or c.get("title")),
                             ts(c.get("created")), js(c)))

    db.executemany(f"INSERT INTO tasks VALUES ({','.join('?' * 30)})", rows)
    db.executemany("INSERT OR IGNORE INTO tags VALUES (?)", {(n,) for _, n in tag_rows})
    db.executemany("INSERT INTO task_tags VALUES (?,?)", sorted(tag_rows))
    db.executemany("INSERT INTO subtasks VALUES (?,?,?,?,?,?,?)", sub_rows)
    db.executemany("INSERT INTO comments VALUES (?,?,?,?,?)", com_rows)
    db.executemany("INSERT INTO user VALUES (?,?)", [
        (k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
        for k, v in user.items() if k != "password"])

    db.commit()
    bad = db.execute("PRAGMA foreign_key_check").fetchall()
    for tname in ("tasks", "projects", "goals", "contexts", "tags", "task_tags",
                  "subtasks", "comments"):
        print(f"  {tname:10} {db.execute(f'SELECT count(*) FROM {tname}').fetchone()[0]}")
    print(f"  foreign key problems: {len(bad)}")
    db.close()
    print(f"-> {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", default="export")
    ap.add_argument("--out", default=os.path.join("export", "doit.db"))
    a = ap.parse_args()
    build(a.src, a.out)


if __name__ == "__main__":
    main()
