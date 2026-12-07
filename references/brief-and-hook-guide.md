# 极速归来轻提示 Hook 与跨平台封装部署指南 (`brief-and-hook-guide.md`)

`project-propeller` 为 **100% Python 标准库零依赖、跨平台（Windows / macOS / Linux）可移植包**，平时零后台轮询自启；当你离席前留存了未读简报时，由全局极速钩子在下次新开会话时智能轻提示。

---

## 一、一键跨平台挂载与自检（封装部署入口）

将本技能目录放置到任意机器的 `.agents/skills/project-propeller`（或 `~/.gemini/config/skills/project-propeller`）后，执行以下两条命令即可完成挂载与自检：

```bash
# 1. 自动识别当前系统 Python 解释器并幂等写入 ~/.gemini/config/hooks.json（保留既有其他钩子）
python "<SKILL_DIR>/scripts/propel.py" install-hook

# 2. 在隔离临时目录运行全功能闭环自检（中文目录名、静态探针、跨轮升维、会话防重入、静音与销账）
python "<SKILL_DIR>/scripts/propel.py" selftest
```

---

## 二、极速无子进程 Hook 工作机制（`hook_fast.py`）

1. **99% 日常空跑快路（免 `site-packages` 扫描、0 子进程）**：
   - 使用 `python -S -X utf8` 启动，跳过第三方站点包目录扫描；
   - 首行检查 `~/.agents/propeller/unread_index.json`：全机无未读简报时，不加载重模块、**绝不拉起 `git` 子进程**，直接输出 `{}` 退出。
2. **单会话严格防刷屏（`notified_conversations`）**：
   - 有未读简报时，每个新会话 `conversationId` 仅在首轮消息注入 **1 次**提醒，同一会话后续的所有工具步与追问全部秒回 `{}`。
3. **紧急救火自动退让**：
   - 首轮输入含 `报错 / 崩溃 / 异常 / 紧急 / 救火 / 修一下 / traceback / hotfix` 时，仅静默附 1 行备注，不展开长篇路线图，且保留 `unread: true` 留待排障后下一轮正常开工再看。

---

## 三、常用状态与静音命令速查

```bash
# 查看最新简报及所有 file:/// 源码锚点的实时完好度（intact / shifted / changed）与跨轮升维状态
python "<SKILL_DIR>/scripts/propel.py" brief --project "/path/to/project" --mode full

# 审阅完毕销账（同时清空 unread_index.json 极速索引）
python "<SKILL_DIR>/scripts/propel.py" ack --project "/path/to/project"

# 永久静音某条不打算采纳的建议或方向（后续推演不再唠叨）
python "<SKILL_DIR>/scripts/propel.py" mute "导出功能暂不做" --project "/path/to/project" --reason "当前阶段仅本地使用"

# 查看或取消静音项
python "<SKILL_DIR>/scripts/propel.py" list-mutes --project "/path/to/project"
python "<SKILL_DIR>/scripts/propel.py" unmute "<mute_id_或关键词>" --project "/path/to/project"
```
