---
name: project-propeller
description: "项目推进器：阶段复盘与全局架构隐患扫描（对拍账本/记忆/源码，查 API 断链、僵尸守卫与推进序列）。触发：项目推进器、阶段复盘、查隐患、下一步干什么。"
---

# 项目推进器 (`project-propeller`)

> **核心设计哲学**：跳出日常编码的「隧道执行态」，切换到**「产品与架构推进幕僚态」**。
> 1. **项目推进为主，拒绝沦为“Git 保安”**：简报 **≥80% 的篇幅与全部核心推进步骤必须聚焦项目本身**——围绕**核心功能补齐、端到端主链路打通、模块优化方向、新增功能建议、具体测试补强与架构暗雷拆解**给出有视野的推进路线；Git 未提交/无 `.gitignore`（只要没有真实合并冲突或真实密钥泄漏）**绝不许霸占风险榜首、第 1 步或首步点火指令**，最多在文末附 1 行顺手备忘。
> 2. **三维真相交叉核验**：同时对拍 **近期对话意图（`MapleMem` 会话摘要与待审结论） ↔ 仓内计划台账 ↔ 实盘源码与静态探针**，既不被过期文档带偏，也不重复推荐刚试错放弃的废案。
> 3. **先看全局再提建议**：先读 `module_landscape`（模块能力地图、孤儿能力、成熟阶段），再从「新增功能 / 模块优化 / 模块测试」三栏给出向前推进建议，而不是只盯着几个 bug 打补丁。
> 4. **五层准确率护栏（硬约束）**：模块全景先读 → 每条建议带「两张证」→ 三维意图对齐 → 「万金油淘汰三问」→ 跨轮静音闭环。宁可少提一条，也不提交没有源码依据的通用废话。
> 5. **只抓单测绿灯掩盖下的结构性暗雷与验证缺口**：不挑命名与格式；专抓功能半成品断头路、前后端 API 路由断链、半解耦僵尸守卫、静默吞错、本机路径硬编码、测试晚于代码失步，以及「离线单测全绿但缺真实运行面联调」的验证幻觉。
> 6. **纯参谋边界**：只交付高密度 Markdown 诊断与方向型开工提示词；**无后台轮询自启，绝不改业务码，绝不预写繁琐的 `dev-spec.md` / `test-spec.md` 草案**。

---

## 0. 五零安全铁律（零例外）

1. **零业务写盘**：严禁创建、修改、格式化或删除被检仓库内的任何源码、文档、配置或测试文件。
2. **零 Git 变更**：仅允许只读 Git 查询（`status` / `diff` / `log` / `worktree list`），严禁 `commit`、`reset`、`checkout`、`stash`、`clean`、`push`。
3. **零服务与真机扰动**：严禁启动/重启/关闭 Web 服务、Docker 容器、数据库进程、桌面 GUI、浏览器或 Playwright。
4. **零外部账本刷写**：严禁写在线云表或修改 `.project-to-act` / `.anchorline` 正式账本；简报与静音表仅存仓外 `~/.agents/propeller/<slug>-<hash8>/`。
5. **零密值触碰 & 在途半成品豁免**：严禁读取 `.env` / 密钥库 / PII 明文；对雷达标记为 `wip_in_flight`（`<15m` 刚改未停稳文件）开启**半成品保护**，禁止将写到一半的语句误报为缺陷。

---

## 1. 调用入口路由

将 `<SKILL_DIR>` 替换为当前 `SKILL.md` 所在目录（脚本位于 [scripts/propel.py](./scripts/propel.py)）：

| 用户意图 | 执行命令与流程 | 状态语义 |
| :--- | :--- | :--- |
| **① 阶段复盘与走向推演**<br>*(“推进器 / 下一步干什么 / 查隐患看走向”)* | 跑 **§2 标准五步推演流** | 当面直接汇报加 `--mark-read` 落盘历史快照；若用户是离席前生成留待下次开工看，不加 `--mark-read` 以启用下次新会话轻提示 |
| **② 调阅与销账未读简报**<br>*(“看推进简报” 或新会话收到轻提示后审阅)* | `python "<SKILL_DIR>/scripts/propel.py" brief --project "<ROOT>" --mode full` → 审阅后跑 `ack --project "<ROOT>"` | 实时核验源码片段哈希（`intact` / `shifted` / `changed`），销账后清空全局极速未读索引 |
| **③ 永久静音否决项**<br>*(“这条以后别提了 / 静音掉”)* | `python "<SKILL_DIR>/scripts/propel.py" mute "<关键词或结论>" --project "<ROOT>" --reason "<原因>"`（取消用 `unmute`，查看用 `list-mutes`） | 写入项目级 `mutes.json`，后续 `scan` 与简报永久屏蔽该建议 |
| **④ 跨机安装挂载与自检**<br>*(首次封装部署到新环境时)* | `python "<SKILL_DIR>/scripts/propel.py" install-hook` + `selftest` | 自动识别当前系统 Python 挂载极速钩子并执行跨平台隔离自检 |

极速归来轻提示 Hook（[scripts/hook_fast.py](./scripts/hook_fast.py)）与静音/锚点命令详解见 [references/brief-and-hook-guide.md](./references/brief-and-hook-guide.md)。

---

## 2. 标准五步推演流（Radar → Intent Align → Deep Audit → Sequence → Save）

### Step 1：跑确定性深度雷达（一次命令拿全代码探针 + 模块全景 + 会话记忆，禁盲搜）

```bash
python "<SKILL_DIR>/scripts/propel.py" scan --project "<PROJECT_ROOT>"
```

一次性读取以下十组客观信号：
- `project_archetype`：自动识别技术栈（`python` / `node_js_ts` / `rust` / `go` / `cpp_native`）与交互形态（`web_app` / `desktop_gui` / `hybrid_desktop_and_web` / `cli_sdk_or_daemon` / `agent_plugin_or_mcp`），按真实产品形态匹配验证要求（**严禁对无界面 CLI/SDK 机械套用“缺浏览器测试”**）；
- `module_landscape`（**v3 模块全景雷达，先读再提建议**）：
  - `module_capability_map`：按逻辑模块聚合的源码规模、最大文件、配对测试数与覆盖信号（`covered` / `untested` / `minimal`）——用来判断“项目实际由哪些能力块组成、哪些裸奔”；
  - `unwired_module_candidates`：生产未接线但可能已具备能力的孤儿模块（`tested_only_unwired_in_prod` 为最高置信度：只有测试在调用）——**提新增功能前必须在这里查重，禁止重复造轮子**；
  - `maturity_stage`：`prototype_early` / `core_building` / `integration_and_qa` / `mature_iteration` 自动定级与边界建议——**后续所有建议必须与阶段匹配**；
- `muted_topics_do_not_nag`：用户明确拉黑/暂不考虑的方向（**严禁在本次结论中再次推荐**）；
- `maplemem_recent_context`：只读提取自 `~/.shadow-memory/memory.sqlite`（已滤除子代理噪声；若目标机器未安装 MapleMem 则自动优雅跳过）的置顶决策/约束、待审候选结论与最近 72h 已完成对话摘要；
- `previous_brief`：距上次简报的新提交增量，以及跨轮仍未修复的代码锚点（`unfixed_anchors_from_previous_rounds`，自带 `[跨 N 轮未清 · 风险放大]` 标记）；
- `worktree_triage`：脏工作树四桶分流（`landed_uncommitted` 已停稳待交业务成果 vs. `untracked_runtime_or_local_artifacts` 运行数据/参考仓/本地配置勿误 `git add -A` vs. `wip_in_flight` 在途保护区 vs. `hygiene_hazards` 杂物/冲突/疑似密钥）；无 Git 目录时检查 `git_topology.warning`；
- `governance_and_drift`：全栈通用五级治理文档（自动覆盖 `HANDOFF.md`、`PROGRESS.md`、`01-*.md`、`.anchorline/baseline.json`、`.vibecollab`、`.project-to-act`、`docs/handoff/` 等）、台账滞后任务包（`ledger_lag_candidates`）、文档死链；
- `deep_code_probes`：**前后端 `/api/...` 路由断链候选**、**多语言近期改动高危坏味道**（Python `except: pass` 与 JS/TS 空 `catch {}`、`zombie_guard_after_deprecated_comment`、`hardcoded_machine_path`）、**静态资源 `?v=` 缓存漂移**、**词边界配对的陈旧测试模块**（`code_newer_than_paired_tests`）。

### Step 2：对齐「五级真相源优先级」（高优先级推翻低优先级）

1. **Tier 1 · 最新拍板与静音红线**：`muted_topics_do_not_nag`、`AGENTS.md` / `GEMINI.md` / `CLAUDE.md`、`.anchorline/baseline.json`（`ANN-*` 人工批注与 `current_focus`）、`maplemem_recent_context` 置顶决策与近期对话结论。
2. **Tier 2 · 近期活跃台账与任务规格**：`HANDOFF.md`、`.project-to-act/PROJECT_*.md`、`docs/handoff/`、根级/文档区编号方案书、`docs/codex-tasks/` 与 `docs/zcode-tasks/` 最新规格、QA 报告。
3. **Tier 3 · 实盘源码与静态探针证据**：真实函数实现、路由/工具注册与测试断言。
4. **Tier 4 · 早期宏观文档（默认存疑）**：久未更新的 `README.md` / `TODO.md` —— 必须经过覆盖校验，禁止顺着旧惯性瞎推。

### Step 3：定点精读源码，过「五层准确率护栏」与「五维推进透镜」（详见 [references/diagnostic-playbook.md](./references/diagnostic-playbook.md)）

**五层准确率护栏（逐条自检，缺一层就不许落笔）**：

1. **模块全景先读**：动笔前必须先看 `module_landscape` 的三组事实——哪些模块已覆盖、哪些是孤儿能力、项目处于哪个成熟阶段；**严禁脱离 `maturity_stage` 推荐过度设计**（原型期不推治理大工程，成熟期不反复补基础脚手架）。
2. **现状证据 + 查重「两张证」**：
   - **证一 · 现状证据**：提任何模块优化、测试建设或避坑结论前，必须用 `read_file` 打开对应源码并挂行号锚点 `[file.py](file:///abs/path#L10-L20)`；没有源码实证的判断一律删除。
   - **证二 · 查重证据**：提新增功能前，必须对照 `module_capability_map` 与 `unwired_module_candidates` 确认仓库里真无现成实现；若已有半成品/孤儿模块，必须明确写成「在某个已有模块上延伸接线」，**严禁重复造轮子**。
3. **三维意图对齐**：把**用户近期对话意图 ↔ 仓内计划台账 ↔ 实盘源码**三者对齐；与 Tier 1 拍板冲突、已被新实现覆盖或刚被否决的方案，直接剔除或标 `[已被新实现覆盖 · 砍掉勿重做]`。
4. **「万金油淘汰三问」**（任一问不过就删除该条建议）：
   - ① **换项目名测试**：把项目名/领域词换掉后这句话依然成立？那是通用废话，一律删除；
   - ② **用户价值测试**：做完后用户/开发者到底能多做到什么具体事？说不清具体行为变化就删除；
   - ③ **阶段匹配测试**：该建议是否与 `maturity_stage` 匹配？原型期推微服务治理、成熟期推“先搭骨架”，都属于阶段错配，删除或降级为暂缓项。
5. **跨轮静音闭环**：`unfixed_anchors_from_previous_rounds` 中跨 `≥2` 轮未修的核心阻塞点，经复核仍在则挂 **`[跨 N 轮未清 · 风险放大]`**；`muted_topics_do_not_nag` 内的主题绝对静默，已销账/已修项不得换皮重提。

**五维推进透镜（在护栏内做深）**：

1. **产品功能与主链路完备度（核心主轴）**：站在真实用户视角审视——当前已落盘模块离「端到端顺手用起来 / 达成下一里程碑」还缺哪些**关键功能模块、调用编排入口或核心交互闭环**？区分 `已做未记`、`[已被新实现覆盖 · 砍掉勿重做]` 与 `[核心功能/闭环缺口]`；优先把 `unwired_module_candidates` 中的半成品接到真实链路上。
2. **精准测试补强与真机验证债务（核心主轴）**：结合 `project_archetype.recommended_real_surface_check`、`module_capability_map.test_coverage_signal` 与 `code_newer_than_paired_tests`，点名**具体哪几个核心文件/函数、哪条正常或异常反例分支**缺少断言，以及是否需要插入一次 **15～20 分钟受控真机/端到端实测走查**（严禁只喊一句“去补测试”）。
3. **结构性暗雷与跨轮未清升级**：核实 API 路由断链、半解耦僵尸守卫、静默吞错、本机硬编码路径与超大耦合文件拆解需求。
4. **主链路优先 + 反方自检**：功能闭环与高危真缺陷排最前，单模块深水区锦上添花优化压后；对拟推方向做反方自检（“现在直接开发/测试它，有没有未锁住的前置接口或依赖会导致返工？”）。
5. **版本卫生降权隔离（防“Git 保安”偏航）**：仅当 `hygiene_hazards` 检出**真实合并冲突标记或真实密钥泄漏**时才列为阻断项；普通的未提交文件多、无首个 commit 或缺 `.gitignore` **严禁占核心风险与推进建议**，一律折叠至文末 1 行可选附注。

### Step 4：按 v3 四段式参谋模板输出（严禁预写冗长规格文档）

篇幅控制在 1.5 屏以内，所有源码实证必须使用正斜杠可点击行号链接 `[file.py](file:///abs/path#L10-L20)`（供 `save-brief` 自动提取片段哈希做跨轮追踪）：

```markdown
### 一、当前阶段判断（已就绪能力与真实底盘）
- 成熟阶段：`maturity_stage.stage` + 一句实话（已就绪什么，离下一里程碑还差什么）。
- 已就绪能力：...（若有 `wip_in_flight` 在途文件，注明已按半成品保护豁免）
- 真实底盘短板：...（模块覆盖/孤儿能力/主链路缺口，附 `[源码实证]` 链接）
- 须砍掉/合并的旧计划项：`[已被新实现覆盖]` ...

### 二、项目推进建议（新增功能 · 模块优化 · 模块测试）
1. **新增功能建议**
   - 建议：...（对照 `module_capability_map` 已查重 / 或在某孤儿模块上延伸）
   - 依据：[file.py](file:///.../file.py#L10-L20) — 现有能力到哪一步、缺哪块用户价值
   - 做完后用户能：...（具体行为变化，不是“体验更佳”这类空话）
2. **模块优化方向**
   - 目标模块：...（来自 `untested` / 大文件耦合 / 重复实现，附锚点）
   - 优化点：...（具体边界、接口或性能问题）
   - 暂缓项：...（主闭环打通后再动）
3. **模块测试与验收建设**
   - 缺口：...（点名具体文件/函数/异常分支与对应 `test_coverage_signal`）
   - 该补的用例：...（正向 + 反例各一条，说明断言什么）
   - 真实运行面验收：...（按 `recommended_real_surface_check` 给 15～20 分钟受控走查）

### 三、顺手避坑（Top 1–2 真实暗雷）
1. **[暗雷名]**（`[源码实证]` · 若跨轮未修加 `[跨 N 轮未清 · 风险放大]`）
   - 事实锚点：[file.py](file:///.../file.py#L10-L20) — 具体符号或异常逻辑
   - 不处理代价：...
（只留真会踩坑的问题，严禁 Git 刷屏；确有必要时文末附 1 行）
> 顺手备忘（可选）：...

### 四、可选开工提示词（方向型，挑一个直接发）
1. （方向一：1～2 句自然口语，说清想推进的方向和做完后的效果，不谈实现细节）
2. （方向二：1～2 句自然口语，可基于孤儿模块/测试缺口给一个宽松方向）
3. （方向三，可选：...）
```

**「可选开工提示词」硬禁令**：严禁写死具体环境变量名（如 `FOO_BAR_ENV`）、具体测试文件名（如 `tests/test_xxx.py`）、具体文件路径模板或命令行施工单；只给**方向清晰、口吻自然、留足实现空间**的 1～2 句短提示，把细节留到真正开工/规划阶段。

### Step 5：落盘仓外锚点快照

- 若用户明确声明「单纯思考，不要做任何动作」，**跳过此步**，仅在聊天窗口直接输出正文。
- 常规当面复盘：加 `--mark-read` 保存（记录本轮源码锚点供下一轮计算跨轮未清次数，同时不触发下次新会话未读提醒）：
  ```bash
  python "<SKILL_DIR>/scripts/propel.py" save-brief --project "<PROJECT_ROOT>" --markdown-file "<TEMP_MD>" --mark-read
  ```
- 若用户要求“生成推进简报留待下次开工看”：去掉 `--mark-read` 保存，下次新会话将由极速 Hook 自动轻提示。

---

## 3. 落笔前 30 秒自检（缺一即返工）

1. 读过 `module_landscape` 吗？每条建议的阶段匹配吗？
2. 每条优化/测试/避坑都有行号锚点吗？每条新增功能都做过 `module_capability_map` 查重吗？
3. 通过「换项目名 / 用户价值 / 阶段匹配」三问了吗？
4. 静音项与跨轮未清项处理正确吗？
5. 第四节提示词是自然口语方向型，且没有写死环境变量、测试文件名或命令吗？
