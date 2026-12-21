#!/usr/bin/env python3
"""Read-only local web viewer for the SQLite database built by to_sqlite.py.

    python viewer.py                      # opens http://127.0.0.1:8765
    python viewer.py --db export/doit.db --port 8765 --no-browser

The database is opened read-only (SQLite `mode=ro` + `query_only`); the server
listens on 127.0.0.1 only and answers GET requests only. Standard library only.
"""
import argparse
import json
import os
import sqlite3
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "viewer.html")

STATUS_SQL = ("CASE WHEN t.trashed_at IS NOT NULL THEN 'trashed' "
              "WHEN t.completed_at IS NOT NULL THEN 'completed' ELSE 'active' END")
YEAR_SQL = "strftime('%Y', t.created_at)"
NONE = "__none__"  # filter value meaning "not set"

SORTS = {
    "created": "t.created_at", "updated": "t.updated_at",
    "completed": "t.completed_at", "start": "t.start_at",
    "title": "t.title", "priority": "t.priority", "project": "p.name",
}


def connect(db_path):
    uri = "file:" + urllib.parse.quote(os.path.abspath(db_path).replace("\\", "/")) + "?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    db.execute("PRAGMA query_only = ON")
    db.row_factory = sqlite3.Row
    return db


def like(s):
    return "%" + s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def build_where(p, skip=None):
    """WHERE clause for the filters in p, optionally ignoring one facet."""
    conds, args = [], []

    def eq_or_null(key, col):
        v = p.get(key)
        if not v or key == skip:
            return
        if v == NONE:
            conds.append(f"{col} IS NULL")
        else:
            conds.append(f"{col} = ?")
            args.append(v)

    if p.get("status") and skip != "status":
        conds.append(f"{STATUS_SQL} = ?")
        args.append(p["status"])
    eq_or_null("attribute", "t.attribute")
    eq_or_null("project", "t.project_uuid")
    eq_or_null("context", "t.context_uuid")
    eq_or_null("goal", "t.goal_uuid")
    if p.get("tag") and skip != "tag":
        if p["tag"] == NONE:
            conds.append("NOT EXISTS (SELECT 1 FROM task_tags x WHERE x.task_key = t.key)")
        else:
            conds.append("EXISTS (SELECT 1 FROM task_tags x WHERE x.task_key = t.key AND x.tag = ?)")
            args.append(p["tag"])
    if p.get("priority") not in (None, "") and skip != "priority":
        conds.append("t.priority = ?")
        args.append(int(p["priority"]))
    if p.get("year") and skip != "year":
        conds.append(f"{YEAR_SQL} = ?")
        args.append(p["year"])
    if p.get("has_notes"):
        conds.append("t.notes IS NOT NULL AND t.notes <> ''")
    if p.get("has_comments"):
        conds.append("EXISTS (SELECT 1 FROM comments c WHERE c.task_key = t.key)")
    if p.get("has_subtasks"):
        conds.append("EXISTS (SELECT 1 FROM subtasks s WHERE s.task_key = t.key)")
    q = (p.get("q") or "").strip()
    if q:
        conds.append(
            "(t.title LIKE ? ESCAPE '\\' OR t.notes LIKE ? ESCAPE '\\' "
            "OR EXISTS (SELECT 1 FROM subtasks s WHERE s.task_key = t.key AND s.title LIKE ? ESCAPE '\\') "
            "OR EXISTS (SELECT 1 FROM comments c WHERE c.task_key = t.key AND c.content LIKE ? ESCAPE '\\'))")
        args += [like(q)] * 4
    return (" WHERE " + " AND ".join(conds)) if conds else "", args


FROM = """ FROM tasks t
 LEFT JOIN projects p ON p.uuid = t.project_uuid
 LEFT JOIN contexts c ON c.uuid = t.context_uuid
 LEFT JOIN goals g ON g.uuid = t.goal_uuid"""


def api_meta(db, p):
    rows = lambda sql: [dict(r) for r in db.execute(sql)]
    return {
        "projects": rows("SELECT uuid, name, status, completed_at FROM projects ORDER BY name"),
        "contexts": rows("SELECT uuid, name, is_deleted FROM contexts ORDER BY pos, name"),
        "goals": rows("SELECT uuid, name FROM goals ORDER BY name"),
        "tags": rows("SELECT name FROM tags ORDER BY name"),
        "total": db.execute("SELECT count(*) FROM tasks").fetchone()[0],
        "user": {r["key"]: r["value"] for r in db.execute(
            "SELECT key, value FROM user WHERE key IN ('nickname','account')")},
    }


def api_facets(db, p):
    """Counts for every facet value, each computed under all *other* filters."""
    facets = {
        "status": STATUS_SQL, "attribute": "t.attribute",
        "project": "t.project_uuid", "context": "t.context_uuid",
        "goal": "t.goal_uuid", "priority": "t.priority", "year": YEAR_SQL,
    }
    out = {}
    for name, expr in facets.items():
        w, a = build_where(p, skip=name)
        out[name] = {NONE if k is None else str(k): n for k, n in db.execute(
            f"SELECT {expr} AS k, count(*) FROM tasks t{w} GROUP BY k", a)}
    w, a = build_where(p, skip="tag")
    tags = {r[0]: r[1] for r in db.execute(
        f"SELECT x.tag, count(*) FROM tasks t JOIN task_tags x ON x.task_key = t.key{w} GROUP BY x.tag", a)}
    untagged = db.execute(
        f"SELECT count(*) FROM tasks t{w}{' AND' if w else ' WHERE'} "
        "NOT EXISTS (SELECT 1 FROM task_tags x WHERE x.task_key = t.key)", a).fetchone()[0]
    tags[NONE] = untagged
    out["tag"] = tags
    return out


def api_tasks(db, p):
    w, a = build_where(p)
    total = db.execute(f"SELECT count(*){FROM}{w}", a).fetchone()[0]
    col = SORTS.get(p.get("sort"), "t.created_at")
    order = "ASC" if p.get("order") == "asc" else "DESC"
    size = max(1, min(int(p.get("size") or 100), 500))
    page = max(1, int(p.get("page") or 1))
    sql = f"""SELECT t.key, t.title, t.attribute, {STATUS_SQL} AS status, t.priority,
        p.name AS project, c.name AS context, g.name AS goal,
        (SELECT group_concat(tag, ', ') FROM task_tags x WHERE x.task_key = t.key) AS tags,
        t.start_at, t.end_at, t.completed_at, t.created_at, t.updated_at,
        (t.notes IS NOT NULL AND t.notes <> '') AS has_notes,
        (SELECT count(*) FROM subtasks s WHERE s.task_key = t.key) AS n_subtasks,
        (SELECT count(*) FROM comments m WHERE m.task_key = t.key) AS n_comments
        {FROM}{w} ORDER BY {col} {order} NULLS LAST, t.created_at DESC
        LIMIT ? OFFSET ?"""
    items = [dict(r) for r in db.execute(sql, a + [size, (page - 1) * size])]
    return {"total": total, "page": page, "size": size, "items": items}


def api_task(db, p):
    key = p.get("key") or ""
    r = db.execute(f"""SELECT t.*, {STATUS_SQL} AS status, p.name AS project,
        p.status AS project_status, c.name AS context, g.name AS goal{FROM}
        WHERE t.key = ?""", [key]).fetchone()
    if not r:
        return None
    t = dict(r)
    t.pop("raw", None)
    for k in ("repeater", "reminders", "sources"):
        if t.get(k):
            t[k] = json.loads(t[k])
    t["tags"] = [x[0] for x in db.execute(
        "SELECT tag FROM task_tags WHERE task_key = ? ORDER BY tag", [key])]
    t["subtasks"] = [dict(x) for x in db.execute(
        "SELECT title, completed_at, created_at FROM subtasks WHERE task_key = ? "
        "ORDER BY pos, created_at", [key])]
    t["comments"] = [dict(x) for x in db.execute(
        "SELECT content, created_at "
        "FROM comments WHERE task_key = ? ORDER BY created_at", [key])]
    return t


ROUTES = {"/api/meta": api_meta, "/api/facets": api_facets,
          "/api/tasks": api_tasks, "/api/task": api_task}


class Handler(BaseHTTPRequestHandler):
    db_path = None
    allowed_hosts = set()

    def log_message(self, fmt, *args):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        # Reject requests whose Host is not this server (DNS-rebinding guard).
        if self.headers.get("Host", "") not in self.allowed_hosts:
            return self.send(403, '{"error":"forbidden host"}')
        u = urllib.parse.urlsplit(self.path)
        if u.path in ("/", "/index.html"):
            with open(PAGE, "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        fn = ROUTES.get(u.path)
        if not fn:
            return self.send(404, '{"error":"not found"}')
        params = dict(urllib.parse.parse_qsl(u.query))
        db = connect(self.db_path)
        try:
            res = fn(db, params)
        except (ValueError, sqlite3.Error) as e:
            return self.send(400, json.dumps({"error": str(e)}))
        finally:
            db.close()
        if res is None:
            return self.send(404, '{"error":"not found"}')
        self.send(200, json.dumps(res, ensure_ascii=False))

    def do_POST(self):
        self.send(405, '{"error":"read-only"}')

    do_PUT = do_DELETE = do_PATCH = do_POST


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=os.path.join("export", "doit.db"))
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(a.db):
        raise SystemExit(f"Database not found: {a.db}  (run `python to_sqlite.py` first)")
    connect(a.db).execute("SELECT count(*) FROM tasks").fetchone()  # fail early
    Handler.db_path = a.db
    Handler.allowed_hosts = {f"127.0.0.1:{a.port}", f"localhost:{a.port}"}
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"Doit.im viewer (read-only): {url}   database: {os.path.abspath(a.db)}")
    print("Press Ctrl+C to stop.")
    if not a.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
