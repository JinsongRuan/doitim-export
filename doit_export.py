#!/usr/bin/env python3
"""Export all your Doit.im data (active, completed/archived and trashed tasks,
projects, goals, contexts, tags, comments, subtasks) to local JSON + CSV,
using your browser login cookie. Pure standard library, Python 3.8+.

Cookie: NEVER put it in this file. Provide it via one of (first match wins):
  --cookie-file PATH   file holding the Cookie header value, or a pasted
                       "Copy as cURL" command (the Cookie is extracted)
  env DOIT_COOKIE      the Cookie header value
  ./cookie.txt         default cookie file (gitignored)

Commands:
  check     verify the cookie works
  export    fetch everything into ./export/
  csv       (re)build CSV files from ./export/*.json

Endpoints (reverse-engineered from the i.doitim.com web app JS):
  /api/resources_init                    user, projects, goals, contexts, tags...
  /api/projects/all, /api/goals/all, /api/tags
  /api/tasks/<box>                       inbox today tomorrow next scheduled
                                         someday waiting completed trash
  /api/tasks/archive/monthly/<ms>        completed tasks archived in that month
  /api/tasks/<project|goal|context>/<uuid>[/completed|/archived]
  /api/comments/<uuid>[/archived], /api/subtasks/<uuid>[/archived]
"""
import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE = "https://i.doitim.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
BOXES = ["inbox", "today", "tomorrow", "next", "scheduled", "someday",
         "waiting", "completed", "trash"]


# ----------------------------------------------------------------- cookie --
def load_cookie(path_arg):
    raw = None
    if path_arg:
        with open(path_arg, encoding="utf-8") as f:
            raw = f.read()
    elif os.environ.get("DOIT_COOKIE"):
        raw = os.environ["DOIT_COOKIE"]
    elif os.path.exists("cookie.txt"):
        with open("cookie.txt", encoding="utf-8") as f:
            raw = f.read()
    if not raw or not raw.strip():
        sys.exit("No cookie. Put the Cookie header value in ./cookie.txt "
                 "(or use --cookie-file / env DOIT_COOKIE).")
    raw = raw.strip()
    # Pasted "Copy as cURL" (bash/POSIX or cmd): pull out the cookie.
    m = (re.search(r"-H\s+[\^]?[\"']cookie:\s*(.+?)[\^]?[\"']", raw, re.I | re.S)
         or re.search(r"(?:-b|--cookie)\s+[\^]?[\"'](.+?)[\^]?[\"']", raw, re.S))
    if m:
        raw = m.group(1)
        if "^" in raw:  # cmd.exe-style cURL escapes special chars with ^
            raw = raw.replace("^", "")
    raw = re.sub(r"^cookie:\s*", "", raw, flags=re.I)
    return " ".join(raw.split())


# ------------------------------------------------------------------- http --
class Client:
    def __init__(self, base, cookie, delay):
        self.base = base.rstrip("/")
        self.cookie = cookie
        self.delay = delay
        self.n = 0

    def get(self, path):
        url = f"{self.base}/{path.lstrip('/')}"
        req = urllib.request.Request(url, headers={
            "Cookie": self.cookie,
            "Accept": "application/json, text/plain, */*",
            "X-Requested-With": "XMLHttpRequest",
            "User-Agent": UA,
            "Referer": self.base + "/home/",
        })
        for attempt in range(5):
            time.sleep(self.delay)
            self.n += 1
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    status, body = r.status, r.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as e:
                status, body = e.code, e.read().decode("utf-8", "replace")
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                print(f"   ! {path}: {e}; retry {attempt + 1}")
                time.sleep(2 ** attempt)
                continue
            if status in (429, 500, 502, 503, 504) and attempt < 4:
                time.sleep(2 ** attempt * 2)
                continue
            if status == 401:
                sys.exit(f"401 on {url}: cookie invalid/expired. "
                         "Log in again and refresh cookie.txt.")
            try:
                data = json.loads(body)
            except ValueError:
                data = None
            return status, data, body
        return 0, None, ""

    def entities(self, path):
        st, data, body = self.get(path)
        if st != 200 or not isinstance(data, dict):
            print(f"   ! {path}: HTTP {st} {body[:120]!r}")
            return [], data
        return data.get("entities") or [], data


# ----------------------------------------------------------------- helpers --
def task_key(t):
    k = t.get("uuid") or t.get("id")
    if t.get("repeat_no"):
        k = f"{k}_{t['repeat_no']}"
    return str(k)


def save(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load(path, default=None):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def fmt_dur(sec):
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


class Progress:
    """One-line progress bar (stdlib only). Redraws in place on a terminal;
    prints a line every 30 s / 100 items when output is redirected."""

    def __init__(self, total, cached_before):
        self.total, self.todo = total, max(total - cached_before, 0)
        self.n = self.fetched = self.cached = self.comments = self.subtasks = 0
        self.t0 = time.time()
        self.tty = sys.stdout.isatty()
        self.last_print = 0.0

    def step(self, n, fetched, n_comments, n_subtasks):
        self.n = n
        self.fetched += fetched
        self.cached += not fetched
        self.comments += n_comments
        self.subtasks += n_subtasks
        now = time.time()
        if self.tty:
            if now - self.last_print >= 0.2 or n == self.total:
                self.last_print = now
                sys.stdout.write("\r" + self.line() + " ")
                sys.stdout.flush()
        elif now - self.last_print >= 30 or n % 100 == 0 or n == self.total:
            self.last_print = now
            print(self.line(), flush=True)

    def line(self):
        pct = self.n / self.total if self.total else 1
        bar = "#" * int(pct * 25) + "-" * (25 - int(pct * 25))
        el = time.time() - self.t0
        left = self.todo - self.fetched
        if self.fetched and left > 0:
            eta = f"剩余约 {fmt_dur(el / self.fetched * left)}"
        else:
            eta = "剩余 0:00:00" if left <= 0 else "剩余 计算中"
        return (f"[{bar}] {self.n}/{self.total} {pct:6.1%} | 本次抓取 {self.fetched} "
                f"缓存 {self.cached} | 评论 {self.comments} 子任务 {self.subtasks} | "
                f"用时 {fmt_dur(el)} {eta}")

    def done(self):
        if self.tty and self.n:
            sys.stdout.write("\n")
            sys.stdout.flush()


def merge_by_uuid(*lists):
    out = {}
    for lst in lists:
        for o in lst or []:
            k = o.get("uuid") or o.get("id")
            out[k] = {**out.get(k, {}), **o}
    return list(out.values())


# ---------------------------------------------------------------- commands --
def cmd_check(args):
    cli = Client(args.base, load_cookie(args.cookie_file), args.delay)
    st, data, body = cli.get("api/resources_init")
    if st != 200 or not isinstance(data, dict):
        sys.exit(f"api/resources_init -> HTTP {st}: {body[:300]}")
    r = data.get("resources", {})
    print(f"Cookie OK. account={r.get('user', {}).get('account')}  "
          f"projects={len(r.get('projects', []))} contexts={len(r.get('contexts', []))} "
          f"goals={len(r.get('goals', []))} tags={len(r.get('tags', []))}")


def cmd_export(args):
    cli = Client(args.base, load_cookie(args.cookie_file), args.delay)
    out = args.out
    raw_dir = os.path.join(out, "raw")
    counts = {}

    # 1. metadata ---------------------------------------------------------
    st, init, body = cli.get("api/resources_init")
    if st != 200 or not isinstance(init, dict):
        sys.exit(f"api/resources_init -> HTTP {st}: {body[:300]}")
    save(os.path.join(raw_dir, "resources_init.json"), init)
    res = init.get("resources", {})
    user = dict(res.get("user") or {})
    user.pop("password", None)
    projects = merge_by_uuid(cli.entities("api/projects/all")[0], res.get("projects"))
    goals = merge_by_uuid(cli.entities("api/goals/all")[0], res.get("goals"))
    tags = merge_by_uuid(cli.entities("api/tags")[0], res.get("tags"))
    meta = {
        "user": user, "projects": projects, "goals": goals, "tags": tags,
        "contexts": res.get("contexts") or [], "filters": res.get("filters") or [],
        "contacts": res.get("contacts") or [],
        "contact_groups": res.get("contact_groups") or [],
        "boxes": res.get("boxes") or [],
    }
    for k, v in meta.items():
        save(os.path.join(out, f"{k}.json"), v)
        if isinstance(v, list):
            counts[k] = len(v)
    print("metadata:", counts)

    # 2. tasks ------------------------------------------------------------
    tasks = {}

    def add(items, source):
        new = 0
        for t in items:
            k = task_key(t)
            if k in tasks:
                tasks[k] = {**t, **tasks[k]}  # keep first, fill missing fields
                tasks[k]["_sources"] = sorted(set(tasks[k]["_sources"]) | {source})
            else:
                tasks[k] = {**t, "_sources": [source]}
                new += 1
        return new

    def grab(name, path):
        cache = os.path.join(raw_dir, name + ".json")
        if args.resume and os.path.exists(cache):
            return load(cache)["entities"]
        items, data = cli.entities(path)
        save(cache, {"path": path, "entities": items,
                     **({k: v for k, v in data.items() if k != "entities"}
                        if isinstance(data, dict) else {})})
        return items

    for box in BOXES:
        items = grab(f"box_{box}", f"api/tasks/{box}")
        print(f" box {box:10} {len(items):5}  (+{add(items, 'box:' + box)} new)")

    # completed tasks archived month by month, from account creation to now
    start = datetime.fromtimestamp((user.get("created") or 1230768000000) / 1000,
                                   timezone.utc)
    now = datetime.now(timezone.utc)
    y, m, total = start.year, start.month, 0
    while (y, m) <= (now.year, now.month):
        ts = int(datetime(y, m, 15, 12, tzinfo=timezone.utc).timestamp() * 1000)
        items = grab(f"archive_{y}-{m:02d}", f"api/tasks/archive/monthly/{ts}")
        total += len(items)
        add(items, f"archive:{y}-{m:02d}")
        if items or m == 12:
            print(f" archive {y}-{m:02d} {len(items):5}  (archived so far {total})")
        m += 1
        if m > 12:
            y, m = y + 1, 1

    # per project / goal / context (catches anything the boxes miss)
    for kind, objs in (("project", projects), ("goal", goals),
                       ("context", meta["contexts"])):
        new = 0
        for o in objs:
            u = o.get("uuid")
            if not u:
                continue
            for suf in (("",) if kind == "context" else ("", "/completed", "/archived")):
                items = grab(f"{kind}_{u}{suf.replace('/', '_')}",
                             f"api/tasks/{kind}/{u}{suf}")
                new += add(items, f"{kind}:{o.get('name') or o.get('title') or u}{suf}")
        print(f" by {kind:8} ({len(objs)}) +{new} new")

    # Archived boxes also return finished projects/goals as type=project/goal
    # records; move them into projects/goals so task references resolve.
    everything = sorted(tasks.values(), key=lambda t: t.get("created") or 0)
    for kind, lst, fname in (("project", projects, "projects"), ("goal", goals, "goals")):
        extra = [{**o, "name": o.get("name") or o.get("title")}
                 for o in everything if o.get("type") == kind]
        merged = merge_by_uuid(extra, lst)
        lst[:] = merged
        save(os.path.join(out, f"{fname}.json"), merged)
        counts[fname] = len(merged)
    task_list = [t for t in everything if t.get("type") not in ("project", "goal")]
    counts["tasks"] = len(task_list)
    counts["tasks_completed"] = sum(1 for t in task_list if t.get("completed"))
    counts["tasks_with_notes"] = sum(1 for t in task_list if t.get("notes"))
    save(os.path.join(out, "tasks.json"), task_list)
    print(f"\nunique tasks: {len(task_list)}")

    # 3. comments + subtasks per task (optional, slow) ---------------------
    if args.details:
        det_dir = os.path.join(out, "details")
        comments_all = []
        total = len(task_list)
        cached_before = sum(1 for t in task_list if os.path.exists(
            os.path.join(det_dir, f"{task_key(t)}.json")))
        print(f"\n评论/子任务：共 {total} 条任务，之前已抓 {cached_before} 条，"
              f"本次需抓 {total - cached_before} 条（每条 2 个请求）。"
              f"可随时 Ctrl+C 中断，重跑同一命令会续传。")
        prog = Progress(total, cached_before)
        try:
            for n, t in enumerate(task_list, 1):
                k = task_key(t)
                path = os.path.join(det_dir, f"{k}.json")
                det = load(path) if os.path.exists(path) else None
                fetched = det is None
                if fetched:
                    u = urllib.parse.quote(t.get("uuid") or "", safe="")
                    rep = f"/{t['repeat_no']}" if t.get("repeat_no") else ""
                    st_suf = "/archived" if t.get("archived") else ""
                    det = {}
                    for kind in ("comments", "subtasks"):
                        s, data, _ = cli.get(f"api/{kind}/{u}{rep}{st_suf}")
                        det[kind] = (data or {}).get("entities", []) if s == 200 else []
                    save(path, det)
                if det.get("comments"):
                    t["comments"] = det["comments"]
                    comments_all += [{**c, "task_uuid": t.get("uuid"),
                                      "task_title": t.get("title")} for c in det["comments"]]
                if det.get("subtasks"):
                    t["subtasks"] = det["subtasks"]
                prog.step(n, fetched, len(det.get("comments") or []),
                          len(det.get("subtasks") or []))
        except KeyboardInterrupt:
            prog.done()
            sys.exit(f"\n已中断：完成 {prog.n}/{total}，已抓部分保存在 {det_dir}。"
                     "重跑 `python doit_export.py export --resume --details` 会从这里继续。")
        prog.done()
        save(os.path.join(out, "tasks.json"), task_list)
        save(os.path.join(out, "comments.json"), comments_all)
        counts["comments"] = len(comments_all)
        counts["tasks_with_subtasks"] = sum(1 for t in task_list if t.get("subtasks"))

    save(os.path.join(out, "report.json"), {
        "finished": datetime.now().isoformat(), "requests": cli.n, "counts": counts})
    build_csv(out)
    print(json.dumps(counts, ensure_ascii=False))


# --------------------------------------------------------------------- csv --
def fmt_time(v):
    """Epoch ms -> local 'YYYY-MM-DD HH:MM:SS'; 0 -> ''; others unchanged."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if v == 0:
            return ""
        ts = v / 1000 if v > 1e11 else v
        if 946684800 <= ts <= 4102444800:  # 2000..2100
            return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    return v


TIME_KEYS = re.compile(r"^(created|updated|deleted|trashed|completed|archived|"
                       r"start_at|end_at|sent_at|birthday|pay_.*_at|.*_time)$")


def cell(k, v):
    if v is None:
        return ""
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False) if v else ""
    if TIME_KEYS.match(k) and not k.endswith(("estimated_time", "spent_time")):
        return fmt_time(v)
    return v


def write_csv(path, rows, lead=()):
    if not rows:
        return
    keys = [k for k in lead if any(k in r for r in rows)]
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:  # BOM for Excel
        w = csv.writer(f)
        w.writerow(keys)
        for r in rows:
            w.writerow([cell(k, r.get(k)) for k in keys])
    print(f"   wrote {path} ({len(rows)} rows)")


def build_csv(out):
    names = {}
    for kind in ("projects", "goals", "contexts", "tags"):
        for o in load(os.path.join(out, f"{kind}.json"), []) or []:
            for k in (o.get("uuid"), o.get("id")):
                if k:
                    names[str(k)] = o.get("name") or o.get("title") or str(k)

    def resolve(v):
        if isinstance(v, list):
            return "; ".join(str(x.get("name") or x.get("title") or x.get("uuid"))
                             if isinstance(x, dict) else str(names.get(str(x), x))
                             for x in v)
        if isinstance(v, dict):
            return v.get("name") or v.get("title") or v.get("uuid") or ""
        return names.get(str(v), "") if v not in (None, "") else ""

    rows = []
    for t in load(os.path.join(out, "tasks.json"), []) or []:
        r = {k: v for k, v in t.items() if k not in ("comments", "subtasks")}
        for k in ("project", "goal", "context", "tags"):
            if t.get(k):
                r[k + "_name"] = resolve(t[k])
        if t.get("subtasks"):
            r["subtasks"] = "\n".join(
                ("[x] " if s.get("completed") else "[ ] ") + str(s.get("title", ""))
                for s in t["subtasks"])
        if t.get("comments"):
            r["comments"] = "\n".join(
                f"{fmt_time(c.get('created'))} {c.get('content') or c.get('text') or c.get('title') or ''}"
                for c in t["comments"])
        rows.append(r)
    lead = ["uuid", "title", "notes", "completed", "archived", "trashed",
            "start_at", "end_at", "all_day", "priority", "project_name",
            "context_name", "goal_name", "tags_name", "subtasks", "comments",
            "created", "updated", "_sources"]
    write_csv(os.path.join(out, "tasks.csv"), rows, lead)
    for kind in ("projects", "goals", "tags", "contexts", "comments"):
        write_csv(os.path.join(out, f"{kind}.csv"),
                  load(os.path.join(out, f"{kind}.json"), []) or [],
                  ["uuid", "name", "title", "status"])


# -------------------------------------------------------------------- main --
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=BASE, help="default %(default)s")
    ap.add_argument("--cookie-file")
    ap.add_argument("--delay", type=float, default=0.3,
                    help="seconds between requests (default %(default)s)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    e = sub.add_parser("export")
    e.add_argument("--out", default="export")
    e.add_argument("--resume", action="store_true",
                   help="reuse cached export/raw/*.json from a previous run")
    e.add_argument("--details", action="store_true",
                   help="also fetch comments + subtasks for every task (slow)")
    c = sub.add_parser("csv")
    c.add_argument("--out", default="export")
    args = ap.parse_args()
    {"check": cmd_check, "export": cmd_export,
     "csv": lambda a: build_csv(a.out)}[args.cmd](args)


if __name__ == "__main__":
    main()
