# doitim-export

[中文](#中文) | [English](#english)

把 [Doit.im](https://i.doitim.com) 账号里的全部数据导出到本地：JSON、CSV，以及可选的 SQLite 数据库和本地查看界面。

Export everything from your [Doit.im](https://i.doitim.com) account to local JSON and CSV files, and optionally into a SQLite database with a local viewer.

---

## 中文

### 能导出什么

- **任务**：
  - 各个箱子里的任务：收集箱、今日、明日、下一步、日程、将来/也许、等待、已完成、回收站
  - 历年已完成的任务：Doit.im 会把它们按月归档，脚本从注册月份起逐月抓取到当前月
  - 按项目、目标、情境再查一遍，补上前面漏掉的任务
  - 所有任务按 uuid 去重；重复任务的每次实例按 uuid 加序号区分
- **项目、目标、情境、标签**，以及账号设置（不含密码字段）。已完成并归档的项目也会被整理到项目列表里。
- **评论和子任务**（可选，`--details`）：需要逐条任务请求，比较慢，支持中断后续传。
- 每个接口的**原始响应**都会保存下来，方便以后重新处理。

本工具是非官方的。所用接口没有公开文档，是从 Doit.im 网页版的前端代码里分析出来的，以后可能会变。请只用于导出你自己的数据。

### 环境要求

- Python 3.8 或更高版本
- 只用标准库，不需要 `pip install`
- 一个能登录 Doit.im 网页版的账号

### 第一步：获取登录 cookie

脚本用你浏览器里的登录状态访问接口，不需要账号密码。

1. 在浏览器中登录 https://i.doitim.com 。
2. 按 F12 打开开发者工具，切到 **Network（网络）** 面板，然后刷新页面。
3. 右键点击任意一个发往 `i.doitim.com` 的请求，选择 **Copy → Copy as cURL**。`socket.io/...` 这类请求也可以。
   - Chrome/Edge 选 `Copy as cURL (bash)` 或 `(cmd)`，Firefox 选 `Copy as cURL (POSIX)`，都能识别。
4. 在项目目录下新建 `cookie.txt`，把复制的内容整段粘贴进去。脚本会自动从中提取 `Cookie:` 请求头。只粘贴 Cookie 头的值也可以。

脚本按以下顺序查找 cookie，用第一个找到的：

| 方式 | 说明 |
|---|---|
| `--cookie-file 路径` | 指定一个文件，内容格式同 `cookie.txt` |
| 环境变量 `DOIT_COOKIE` | 值为 Cookie 请求头的内容 |
| `./cookie.txt` | 默认位置 |

**cookie 就等于你的登录凭证，请不要分享或提交它。** `.gitignore` 已经排除了 `cookie.txt`、`*.cookie`、`*.har` 和 `export/`。导出完成后，可以在网页版退出登录，让这个 cookie 失效。

### 第二步：检查登录

```
python doit_export.py check
```

成功时会打印 `Cookie OK.`，以及账号名和项目、情境、目标、标签的数量。如果提示 401，说明 cookie 无效或已过期，需要重新登录并更新 `cookie.txt`。

### 第三步：导出

```
python doit_export.py export                      # 导出任务、项目等，结果在 export/
python doit_export.py export --resume             # 复用 export/raw/ 里缓存的任务列表，不重新请求
python doit_export.py export --resume --details   # 在上面基础上，再逐条抓评论和子任务
python doit_export.py csv                         # 只根据 export/*.json 重新生成 CSV，不联网
```

**命令和参数：**

| 参数 | 作用 |
|---|---|
| `export --out 目录` | 输出目录，默认 `export` |
| `export --resume` | 复用 `export/raw/` 里已缓存的箱子、月度归档、项目/目标/情境任务列表。用户信息、项目、目标、标签这些元数据每次都会重新获取。 |
| `export --details` | 每条任务额外请求评论和子任务（每条 2 个请求）。已抓过的保存在 `export/details/`，**无论是否加 `--resume` 都会直接复用**，所以中断后重跑同一条命令就能续传。 |
| `csv --out 目录` | 指定要重新生成 CSV 的目录 |
| `--base URL` | 网页版地址，默认 `https://i.doitim.com` |
| `--delay 秒` | 每个请求之间的间隔，默认 `0.3` |
| `--cookie-file 路径` | 见第一步 |

`--base`、`--delay`、`--cookie-file` 是全局参数，要写在子命令前面，例如：

```
python doit_export.py --delay 1 --cookie-file my_cookie.txt export --resume
```

**关于 `--details` 的耗时：** 每条任务需要 2 个请求，任务有几千条时可能要跑几个小时。运行时会显示一行进度，内容包括：
- 总数、已完成数和百分比
- 本次抓取了多少条、多少条直接用了缓存
- 已发现的评论和子任务数
- 已用时间和预计剩余时间

随时可以按 Ctrl+C 中断。每条任务的结果单独保存，中断不会丢失已抓的数据。

**出错处理：** 遇到网络错误、429 或 5xx 时，脚本会自动退避重试。遇到 401 会立即停止，并提示你更新 cookie。

### 输出文件

| 文件 | 内容 |
|---|---|
| `export/tasks.json`、`tasks.csv` | 所有任务（已去重） |
| `export/projects.*` | 项目，包含已完成、已归档的项目 |
| `export/goals.*`、`contexts.*`、`tags.*` | 目标、情境、标签 |
| `export/comments.json`、`comments.csv` | 所有评论（仅 `--details` 运行完成后生成），每条附带所属任务的 uuid 和标题 |
| `export/user.json` | 账号设置，已去掉 `password` 字段 |
| `export/boxes.json`、`filters.json`、`contacts.json`、`contact_groups.json` | 箱子配置、过滤器、联系人及分组 |
| `export/report.json` | 本次导出的统计数字和请求总数 |
| `export/raw/` | 每个接口的原始响应 |
| `export/details/` | 每条任务的评论和子任务（`--details`） |

**任务里常用的字段：**
- `title`：标题
- `notes`：备注
- `completed`、`archived`、`trashed`：完成、归档、删除的时间，未发生时为 0
- `start_at`、`end_at`：开始、截止时间
- `project`、`context`、`goal`：分别是项目、情境、目标的 uuid
- `tags`：标签
- `_sources`：这条任务是从哪些接口取到的

**CSV 文件：**
- UTF-8 带 BOM 编码，Excel 可以直接打开
- 时间戳会转成运行脚本那台电脑的本地时间
- `tasks.csv` 在 uuid 列旁边加了 `project_name`、`context_name`、`goal_name`、`tags_name` 这几列名称
- 用了 `--details` 时，`tasks.csv` 里还有 `subtasks` 列（每行一条，格式为 `[x] 标题` 或 `[ ] 标题`）和 `comments` 列（每行一条，格式为“时间 内容”）
- 没有数据的类别不会生成对应的 CSV

### 可选：转成 SQLite 数据库

```
python to_sqlite.py                                   # export/ -> export/doit.db
python to_sqlite.py --src export --out other.db       # 指定输入目录和输出文件
```

每次运行都会删除旧的数据库文件并重建。如果之后运行过 `--details`，再执行一次就能把评论和子任务写进去。

| 表/视图 | 内容 |
|---|---|
| `tasks` | 任务。主键 `key` 是 uuid，重复任务的实例为 `uuid_序号`；`project_uuid`、`context_uuid`、`goal_uuid` 关联到下面的表 |
| `projects`、`goals`、`contexts` | 项目、目标、情境 |
| `tags`、`task_tags` | 标签，以及任务与标签的多对多关系 |
| `subtasks`、`comments` | 子任务和评论，通过 `task_key` 关联到任务 |
| `user` | 账号设置（key/value 形式，不含密码） |
| `v_tasks` | 视图：任务附带项目、情境、目标名称和标签，`status` 取值为 `active`、`completed` 或 `trashed` |
| `v_projects` | 视图：每个项目的任务总数和已完成数 |

**存储细节：**
- 时间存为本地时间文本，格式 `YYYY-MM-DD HH:MM:SS`，未设置时为 NULL。可以直接用 SQLite 的日期函数，例如 `strftime('%Y', completed_at)`。
- 网页版会把部分文字存成 HTML 转义形式，比如 `&amp;`；入库时已经还原成普通字符。
- 每张表都有 `raw` 列，保存服务器返回的原始 JSON，可以用 `json_extract` 查询。
- 有些情境、项目或目标已在账号中删除，但仍被任务引用。为了让关联查询完整，入库时会给它们补一行占位记录，名称是 `(已删除的情境)` 或 `(已删除)`。脚本最后会运行外键检查并输出结果。

查询示例：

```sql
-- 每年完成的任务数
SELECT strftime('%Y', completed_at) AS year, count(*) FROM tasks
WHERE completed_at IS NOT NULL GROUP BY year;

-- 在标题和备注中搜索关键词
SELECT title, project, completed_at FROM v_tasks
WHERE title LIKE '%关键词%' OR notes LIKE '%关键词%';

-- 每个项目的完成情况
SELECT name, status, n_tasks, n_completed FROM v_projects ORDER BY n_tasks DESC;
```

可以用 `sqlite3` 命令行，或 [DB Browser for SQLite](https://sqlitebrowser.org/) 这类图形工具打开数据库。

### 可选：在浏览器里查看数据

`viewer.py` 是一个只读的本地查看界面，读取上一步生成的 SQLite 数据库，所以要先运行过 `to_sqlite.py`。它同样只用标准库；`viewer.html` 是它的页面文件，两个文件要放在同一目录。

```
python viewer.py                                      # 读取 export/doit.db，并自动打开浏览器
python viewer.py --db other.db --port 9000            # 指定数据库和端口
python viewer.py --no-browser                         # 只启动服务，不打开浏览器
```

默认地址是 http://127.0.0.1:8765 ，按 Ctrl+C 停止。

- **筛选**：左侧按状态、分类、项目、情境、目标、标签筛选；顶部可以选创建年份、优先级，以及是否有备注、子任务、评论。多个条件同时生效，每个选项旁边显示对应的任务数。
- **搜索**：同时搜索标题、备注、子任务和评论。
- **排序**：按创建、更新、完成、开始时间，或优先级、项目、标题排序，可切换升序和降序。
- **详情**：点击任务，查看备注、子任务、评论和各项时间。
- 筛选条件保存在网址里，刷新后仍然有效，也可以收藏。

“分类”对应任务的 `attribute` 字段：收集箱（`inbox`）、下一步（`next`）、日程（`plan`）、将来/也许（`noplan`）、等待（`waiting`）。

查看器以只读方式打开数据库，不能修改或删除数据；它只监听 `127.0.0.1`，局域网里的其他设备访问不到。界面没有登录验证，运行期间，这台电脑上的其他程序和用户也能访问。

### 用到的接口

以下接口都是从网页版前端代码里分析出来的，供参考：

| 内容 | 接口 |
|---|---|
| 初始数据（用户、项目、目标、情境、标签等） | `GET /api/resources_init` |
| 项目、目标、标签列表 | `GET /api/projects/all`、`/api/goals/all`、`/api/tags` |
| 箱子 | `GET /api/tasks/{inbox,today,tomorrow,next,scheduled,someday,waiting,completed,trash}` |
| 月度归档 | `GET /api/tasks/archive/monthly/<该月内某一时刻的毫秒时间戳>` |
| 按项目、目标查询 | `GET /api/tasks/{project,goal}/<uuid>[/completed\|/archived]` |
| 按情境查询 | `GET /api/tasks/context/<uuid>` |
| 评论、子任务 | `GET /api/comments/<uuid>[/<序号>][/archived]`、`GET /api/subtasks/<uuid>[/<序号>][/archived]` |

### 已知限制

- 附件文件本身不会下载，只在 JSON 里保留附件相关的元数据字段（如 `medias`、`local_attachments`）。
- 联系人只导出列表本身，不按联系人逐个查询任务。
- 已删除的情境、项目，服务器不再返回名称，只能保留 uuid。
- 接口没有公开文档，Doit.im 改版后脚本可能需要调整。
- 脚本只发送 GET 请求，不会修改你账号里的任何数据。

---

## English

### What it exports

- **Tasks**:
  - Every box: Inbox, Today, Tomorrow, Next, Scheduled, Someday, Waiting, Completed and Trash.
  - Completed tasks from all past years. Doit.im archives them by month, so the script fetches each month from the month you signed up through the current month.
  - Tasks fetched again by project, goal and context, which picks up anything the boxes missed.
  - Tasks are de-duplicated by uuid. Each occurrence of a repeating task is keyed as uuid plus its repeat number.
- **Projects, goals, contexts and tags**, plus your account settings (the password field is removed). Completed and archived projects are added to the project list too.
- **Comments and subtasks** (optional, `--details`). These need one request per task, so this step is slow. It can be interrupted and resumed.
- The **raw response** from every endpoint is kept so the data can be reprocessed later.

This is an unofficial tool. The endpoints are undocumented: they were found by reading the Doit.im web app's front-end code, so they may change. Use it only to export your own data.

### Requirements

- Python 3.8 or later.
- Standard library only, so there is nothing to `pip install`.
- An account that can sign in to the Doit.im web app.

### Step 1: get your login cookie

The script uses your browser's logged-in session instead of your username and password.

1. Sign in at https://i.doitim.com in your browser.
2. Press F12 to open DevTools, switch to the **Network** panel and reload the page.
3. Right-click any request to `i.doitim.com` and choose **Copy → Copy as cURL**. A `socket.io/...` request works too.
   - Chrome and Edge: `Copy as cURL (bash)` or `(cmd)`. Firefox: `Copy as cURL (POSIX)`. All of these are supported.
4. Create a file named `cookie.txt` in the project folder and paste the whole command into it. The script extracts the `Cookie:` header for you. Pasting only the Cookie header value also works.

The script looks for the cookie in this order and uses the first one it finds:

| Source | Notes |
|---|---|
| `--cookie-file PATH` | A file in the same format as `cookie.txt` |
| `DOIT_COOKIE` environment variable | The value of the Cookie header |
| `./cookie.txt` | The default location |

**Your cookie is your login credential. Never share or commit it.** `.gitignore` already excludes `cookie.txt`, `*.cookie`, `*.har` and `export/`. When the export is finished, you can sign out of the web app to invalidate the cookie.

### Step 2: check the login

```
python doit_export.py check
```

On success it prints `Cookie OK.` with your account name and how many projects, contexts, goals and tags you have. A 401 error means the cookie is invalid or has expired: sign in again and update `cookie.txt`.

### Step 3: export

```
python doit_export.py export                      # export tasks, projects, etc. into export/
python doit_export.py export --resume             # reuse the cached task lists in export/raw/ instead of re-requesting them
python doit_export.py export --resume --details   # same, then also fetch comments and subtasks for each task
python doit_export.py csv                         # rebuild the CSV files from export/*.json only (no network)
```

**Commands and options:**

| Option | What it does |
|---|---|
| `export --out DIR` | Output folder. Default: `export` |
| `export --resume` | Reuse the cached lists in `export/raw/`: boxes, monthly archives, and tasks by project, goal and context. Metadata (user, projects, goals, tags) is always fetched again. |
| `export --details` | Also request the comments and subtasks of every task (2 requests per task). Results are stored in `export/details/` and **are reused whether or not you pass `--resume`**, so rerunning the same command resumes where it stopped. |
| `csv --out DIR` | Folder whose CSV files should be rebuilt |
| `--base URL` | Web app address. Default: `https://i.doitim.com` |
| `--delay SECONDS` | Pause between requests. Default: `0.3` |
| `--cookie-file PATH` | See Step 1 |

`--base`, `--delay` and `--cookie-file` are global options and must come before the command, for example:

```
python doit_export.py --delay 1 --cookie-file my_cookie.txt export --resume
```

**How long `--details` takes:** each task needs 2 requests, so with a few thousand tasks the run can take several hours. While it runs, a single progress line shows:
- How many tasks are done out of the total, and the percentage.
- How many tasks were fetched in this run and how many came from the cache.
- How many comments and subtasks have been found so far.
- Time elapsed and estimated time remaining.

The progress messages are in Chinese.

You can press Ctrl+C at any time. Each task's result is saved separately, so stopping does not lose anything already fetched.

**Error handling:** on network errors, 429 or 5xx responses, the script backs off and retries. On a 401 it stops right away and tells you to refresh the cookie.

### Output files

| File | Contents |
|---|---|
| `export/tasks.json`, `tasks.csv` | All tasks, de-duplicated |
| `export/projects.*` | Projects, including completed and archived ones |
| `export/goals.*`, `contexts.*`, `tags.*` | Goals, contexts and tags |
| `export/comments.json`, `comments.csv` | All comments (only after a completed `--details` run), each with the uuid and title of its task |
| `export/user.json` | Account settings, with the `password` field removed |
| `export/boxes.json`, `filters.json`, `contacts.json`, `contact_groups.json` | Box settings, filters, contacts and contact groups |
| `export/report.json` | Counts for this export and the total number of requests |
| `export/raw/` | Raw response from every endpoint |
| `export/details/` | Comments and subtasks for each task (`--details`) |

**Commonly used task fields:**
- `title`: the task title.
- `notes`: the task's notes.
- `completed`, `archived`, `trashed`: when the task was completed, archived or deleted; 0 if it never was.
- `start_at`, `end_at`: start and due times.
- `project`, `context`, `goal`: the uuids of the task's project, context and goal.
- `tags`: the task's tags.
- `_sources`: which endpoints the task was found in.

**CSV files:**
- Encoded as UTF-8 with a BOM, so Excel opens them directly.
- Timestamps are converted to the local time of the computer running the script.
- `tasks.csv` adds `project_name`, `context_name`, `goal_name` and `tags_name` columns next to the uuids.
- After a `--details` run, `tasks.csv` also has a `subtasks` column (one per line, as `[x] title` or `[ ] title`) and a `comments` column (one per line, as "time text").
- No CSV file is written for a category with no data.

### Optional: build a SQLite database

```
python to_sqlite.py                                   # export/ -> export/doit.db
python to_sqlite.py --src export --out other.db       # choose the input folder and output file
```

Each run deletes the old database file and rebuilds it. If you run `--details` later, run this again to add the comments and subtasks.

| Table / view | Contents |
|---|---|
| `tasks` | Tasks. The primary key `key` is the uuid, or `uuid_N` for occurrences of a repeating task. `project_uuid`, `context_uuid` and `goal_uuid` link to the tables below. |
| `projects`, `goals`, `contexts` | Projects, goals and contexts |
| `tags`, `task_tags` | Tags, and which tasks use which tags (many-to-many) |
| `subtasks`, `comments` | Subtasks and comments, linked to their task by `task_key` |
| `user` | Account settings as key/value pairs (no password) |
| `v_tasks` | View: tasks with project, context and goal names, tags, and a `status` of `active`, `completed` or `trashed` |
| `v_projects` | View: the total and completed task counts for each project |

**How the data is stored:**
- Times are stored as local-time text in the format `YYYY-MM-DD HH:MM:SS`, or NULL when not set, so SQLite date functions work directly, for example `strftime('%Y', completed_at)`.
- The web app stores some text HTML-escaped (such as `&amp;`). This is converted back to plain characters.
- Every table has a `raw` column with the original JSON from the server, which you can query with `json_extract`.
- Some contexts, projects or goals have been deleted from the account but are still referenced by tasks. So that joins stay complete, each one gets a placeholder row named `(已删除的情境)` ("deleted context") or `(已删除)` ("deleted"). The script runs a foreign-key check at the end and prints the result.

Example queries:

```sql
-- Number of tasks completed per year
SELECT strftime('%Y', completed_at) AS year, count(*) FROM tasks
WHERE completed_at IS NOT NULL GROUP BY year;

-- Search titles and notes for a keyword
SELECT title, project, completed_at FROM v_tasks
WHERE title LIKE '%keyword%' OR notes LIKE '%keyword%';

-- Progress of each project
SELECT name, status, n_tasks, n_completed FROM v_projects ORDER BY n_tasks DESC;
```

You can open the database with the `sqlite3` command-line tool or a graphical tool such as [DB Browser for SQLite](https://sqlitebrowser.org/).

### Optional: browse the data in your browser

`viewer.py` is a read-only local viewer for the SQLite database built in the previous step, so run `to_sqlite.py` first. It also uses only the standard library. `viewer.html` is its page and must stay in the same folder.

```
python viewer.py                                      # read export/doit.db and open the browser
python viewer.py --db other.db --port 9000            # choose the database and port
python viewer.py --no-browser                         # start the server without opening a browser
```

The default address is http://127.0.0.1:8765. Press Ctrl+C to stop. The interface is in Chinese only.

- **Filter**: use the sidebar to filter by status, category, project, context, goal and tag. The top bar filters by year created, priority, and whether a task has notes, subtasks or comments. Filters combine, and each sidebar option shows its task count.
- **Search**: looks in titles, notes, subtasks and comments.
- **Sort**: by created, updated, completed or start time, or by priority, project or title, ascending or descending.
- **Details**: click a task to see its notes, subtasks, comments and dates.
- Filters are kept in the URL, so they survive a reload and can be bookmarked.

The category is the task's `attribute` field: Inbox (`inbox`), Next (`next`), Scheduled (`plan`), Someday (`noplan`) and Waiting (`waiting`).

The viewer opens the database read-only and cannot change or delete data. It listens only on `127.0.0.1`, so other devices on your network cannot reach it. There is no login, so other programs and users on the same computer can access it while it is running.

### Endpoints used

These were found by reading the web app's front-end code and are listed for reference:

| Data | Endpoint |
|---|---|
| Initial data (user, projects, goals, contexts, tags, …) | `GET /api/resources_init` |
| Project, goal and tag lists | `GET /api/projects/all`, `/api/goals/all`, `/api/tags` |
| Boxes | `GET /api/tasks/{inbox,today,tomorrow,next,scheduled,someday,waiting,completed,trash}` |
| Monthly archive | `GET /api/tasks/archive/monthly/<a millisecond timestamp within that month>` |
| By project or goal | `GET /api/tasks/{project,goal}/<uuid>[/completed\|/archived]` |
| By context | `GET /api/tasks/context/<uuid>` |
| Comments and subtasks | `GET /api/comments/<uuid>[/<N>][/archived]`, `GET /api/subtasks/<uuid>[/<N>][/archived]` |

### Known limitations

- Attachment files are not downloaded. Only their metadata fields (such as `medias` and `local_attachments`) are kept in the JSON.
- Contacts are exported only as a list. Tasks are not fetched contact by contact.
- The server no longer returns names for deleted contexts and projects, so only their uuids are kept.
- The endpoints are undocumented, so the script may need changes if Doit.im updates its web app.
- The script only sends GET requests and never changes anything in your account.
