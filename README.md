# doit.im 数据导出

网页版地址现在是 https://i.doitim.com 。只用 Python 标准库，不需要 pip install。

## 1. 取 cookie（只存在本地）
登录 i.doitim.com，按 F12 打开 Network，在任意一个 i.doitim.com 请求上（`socket.io/...` 也可以）右键 → Copy as cURL，粘贴到本目录的 `cookie.txt`。
脚本会自动提取里面的 `Cookie:` 头。`cookie.txt` 已加入 `.gitignore`。

## 2. 运行
```
python doit_export.py check              # 确认登录有效
python doit_export.py export             # 全量导出到 export/（约 10 分钟）
python doit_export.py export --details   # 另外逐条抓评论和子任务（每条任务 2 个请求，很慢，可以中断后重跑续传）
python doit_export.py export --resume    # 复用 export/raw/ 里已缓存的响应
python doit_export.py csv                # 只用 JSON 重新生成 CSV
```

## 3. 数据来源（从网页版 JS 里找到的接口）
| 内容 | 接口 |
|---|---|
| 用户、项目、目标、情境、标签 | `/api/resources_init`、`/api/projects/all`、`/api/goals/all`、`/api/tags` |
| 各个箱子 | `/api/tasks/{inbox,today,tomorrow,next,scheduled,someday,waiting,completed,trash}` |
| 历年已完成（归档） | `/api/tasks/archive/monthly/<当月某时刻的毫秒时间戳>`，从注册月份逐月取到当前月 |
| 按项目/目标/情境 | `/api/tasks/{project,goal}/<uuid>[/completed\|/archived]`、`/api/tasks/context/<uuid>` |
| 评论、子任务 | `/api/comments/<uuid>[/archived]`、`/api/subtasks/<uuid>[/archived]` |

## 4. 输出
- `export/tasks.json` 和 `tasks.csv`：所有任务按 uuid 去重。`notes` 是备注，`_sources` 记录任务来自哪个箱子或哪个月的归档。
- `export/projects.*`：包括归档数据里出现的已完成项目（`type=project` 的记录）。
- `export/goals.*`、`contexts.*`、`user.json`（已去掉 password 字段）、`report.json`（统计）
- `export/raw/`：每个接口的原始响应
- CSV 是 UTF-8 带 BOM 的，Excel 可以直接打开；时间转成了本地时间，项目、情境、目标的 uuid 旁边附有名称。

## 5. SQLite 数据库
```
python to_sqlite.py        # export/*.json -> export/doit.db（每次重建）
```
| 表/视图 | 内容 |
|---|---|
| `tasks` | 任务：`project_uuid`、`context_uuid`、`goal_uuid` 关联到下面的表，时间字段是本地时间文本，`raw` 列保留原始 JSON |
| `projects` / `goals` / `contexts` | 项目（含已完成的历史项目）、目标、情境；已删除的情境用占位行补齐 |
| `tags` / `task_tags` | 标签，以及任务与标签的多对多关系 |
| `subtasks` / `comments` | 子任务和评论（运行过 `export --details` 才有数据） |
| `user` | 账号设置（key/value，不含密码） |
| `v_tasks` | 视图：任务 + 项目、情境、目标名称 + 标签 + 状态（active/completed/trashed） |
| `v_projects` | 视图：每个项目的任务数和已完成数 |

查询示例（可以用 `sqlite3` 命令行或 DB Browser for SQLite）：
```sql
-- 每年完成多少任务
SELECT strftime('%Y', completed_at) AS year, count(*) FROM tasks
WHERE completed_at IS NOT NULL GROUP BY year;
-- 搜索标题或备注
SELECT title, project, completed_at FROM v_tasks WHERE title LIKE '%发票%' OR notes LIKE '%发票%';
-- 某个项目下的全部任务
SELECT title, status, completed_at FROM v_tasks WHERE project LIKE '%理财%' ORDER BY created_at;
```
