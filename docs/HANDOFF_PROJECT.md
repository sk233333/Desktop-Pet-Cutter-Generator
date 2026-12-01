# 桌宠素材生成器 · 项目交接文档（当前版）

> 面向接手的 AI / 开发者：**不读历史对话也能安全上手**。
> 最后更新：2026-11-25。路径都相对仓库根目录 `Desktop-Pet-Cutter-Generator/`。
>
> **状态真相源是 [PROJECT_STATUS.md](PROJECT_STATUS.md)，本文只做“怎么接”的索引。**
> 两份冲突时以 PROJECT_STATUS.md + 当前源码为准。

---

## 0. 给下一个 AI 的第一段话

当前仓库是“已发布基线 + 一批未审本地功能”的混合状态：

- `origin/main = HEAD = ea591d4`，8 条 tag；R0 发布点与本地未提交批次详见 [HANDOFF_NEW_CHAT.md](HANDOFF_NEW_CHAT.md)。
- 以下 §2 保留 2026-11-25 的历史快照，不是当前工作树结果。
- **没有用户明确授权，不要 commit、不要 push、不要改保护文件。** 只读核查随时可做：
  `git status` / `git log` / `git diff` / `pytest -q` / 保护文件哈希校验都不受此限。

先按这个顺序读：

1. [PROJECT_STATUS.md](PROJECT_STATUS.md) —— 六档状态、缺口、条件、授权、明确不做；
2. 本文 §3 硬约束；
3. 要改哪块，再看 §8 的代码地图与对应 `HANDOFF_*.md`。

---

## 1. 项目是什么

一句话：**一张手办/插画照片 → 透明 PNG 桌宠 → 会动、会眨眼、会做表情、会掉到小桌子上、能聊天的桌面宠物。**

技术栈：Python 3 + PyQt6 + OpenCV + NumPy + Pillow；网络层只用标准库 `urllib`。
零新依赖、零打包权重、默认零网络。

五层职责：

| 层 | 主要文件 | 负责 |
|---|---|---|
| 素材生产 | `ui_app.py`、`cutout_to_pet.py`、`launch.py` | 选图、抠图、标眼睛/发缕、写 manifest |
| 运行时素材 | `anim.py`、`expr_state.py`、`frame_redraw.py` | 眼睛分层、眨眼、视线、头发、表情贴片 |
| 桌面外壳 | `pet_window.py`、`action_bridge.py`、`effect_director.py` | 透明窗口、物理、右键菜单、待机编排 |
| AI 对话 | `chat_worker.py`、`chat_provider.py`、`chat_contract.py`、`model_router.py`、`persona_card.py` | 流式对话、人设、路由、重试、用量、只读人设卡 |
| 外部接入 | `mcp_stdio.py`、`mcp_office.py`、`cloud_office.py` | Trae/MCP、云办公事件投递 |

---

## 2. R0 之前的历史基线（2026-11-25 实测）

| 项 | 值 |
|---|---|
| `origin/main` / `HEAD` | `1cfa1d7` / `1cfa1d7` |
| tags | 7 条，未动 |
| 工作树 | 未提交（约 47 项，含新增文件） |
| 测试 | `python3 -m pytest -q` → **561 passed** |
| Qt-free | `543 passed, 1 skipped`（2026-11-25 真干净 venv 实测，五包、无 PyQt6） |
| FEAT 总数 | 69 = 41 `released_reviewed` + 28 `local_unreviewed` |
| 真缺口 | 2（`TIER1-01` 钥匙串写入、`TIER1-02` 路由完整收口） |
| 等条件 | 5（`COND-01`~`COND-06`，`COND-03` 已于 2026-11-25 实测关闭） |
| 等授权 | 0（`AUTH-01`~`AUTH-05` 已落地为核心模块，转入 `local_unreviewed`，见 UB-15） |
| 明确不做 | 10（`WF-001`~`WF-010`） |
| 已知问题 | 15（`ISSUE-001`~`ISSUE-015`） |

---

## 3. 六档口径（最容易误判，先记这个）

| 状态 | 含义 | 能否当欠账 |
|---|---|---|
| `released_reviewed` | 在 `1cfa1d7` 已放行范围内 | 不是 |
| `local_unreviewed` | 工作树 +146 测试对应批次，用户未审 | **不能，且不计入任何档** |
| `open_tier1` | 真正没做完、授权内可收口 | 是，仅 2 条 |
| `waiting_conditions` | 等真素材 / 评测 / 干净 venv / 触发 | 不是 |
| `waiting_authorization` | Ⅳ 档剩余，需单独授权 | 不是 |
| `wont_fix` | 已否决或设计边界 | **禁止重新捡回** |

三条反直觉规则：

1. **`done` 不是验收**。旧文档的 `done` 已废弃，只看六档枚举。
2. **UI 入口 ≠ 能力接通**。看到菜单项/按钮，必须跟到实现函数再下结论。
3. **默认关 ≠ 没实现**。`false` 只表示默认不联网/不花钱，能力可能已接线。

---

## 4. 怎么跑

```bash
# 主界面
python3 desktop_pet/launch.py --ui
# 或
python3 desktop_pet/ui_app.py

# 直接起桌宠
python3 desktop_pet/pet_window.py
python3 desktop_pet/pet_window.py --sku <sku>          # 指定 SKU
python3 desktop_pet/pet_window.py --mcp-stdio          # 给 Trae 的 stdio 入口

# 无显示环境
QT_QPA_PLATFORM=offscreen python3 desktop_pet/ui_app.py
```

```bash
# 全量测试
python3 -m pytest -q

# 真干净 venv（push 前必须，见 §9）
# CI 五包 = numpy opencv-python-headless pillow matplotlib pytest（不含 PyQt6），
# 与 .github/workflows/tests.yml 保持一致
python3 -m venv /tmp/petvenv && /tmp/petvenv/bin/pip install \
  numpy opencv-python-headless pillow matplotlib pytest
MPLBACKEND=Agg /tmp/petvenv/bin/python -c "import PyQt6"   # 期望 ModuleNotFoundError
MPLBACKEND=Agg /tmp/petvenv/bin/python -m pytest -q
```

---

## 5. 配置：`agent.json`（默认全关）

模板见 `desktop_pet/agent.json.example`。关键默认值：

| 键 | 默认 | 说明 |
|---|---|---|
| `chat.enabled` | `false` | 关闭时 `stream_chat` 直接抛错，零网络 |
| `chat.key_env` | `DESKTOP_PET_API_KEY` | 不写 key 本身 |
| `chat.keyring` | `false` | 只读系统钥匙串；**写入未实现**（TIER1-01）；面板开关已移除，手改仍生效 |
| `chat.retry` | `0` | 已吐字不重试 |
| `chat.usage_log` | `false` | 用量为**估算** |
| `chat.search` | `false` | 第五个独立开关；不与 `chat.enabled` 合并，关闭时请求体不带搜索字段 |
| `routing.enabled` | `false` | chat / vision / reasoning 三任务路由；面板开关已移除（缺任务配置 UI） |
| `agent.enabled` | `false` | L2 循环；`max_steps > 1` 才进运行时 |
| `multi_agent.enabled` | `false` | 多 Agent 扇出，串行 |
| `cloud.enabled` / `consent` | `false` | 只发事件，不自动执行、不回传 |
| `voice.enabled` | `false` | 外部命令 TTS/ASR；面板开关已移除（无命令配置入口） |
| `mcp.allow_ask` | `false` | 与 `chat.enabled` 同时为真才开放 `ask_pet` |
| `weights.sam2` / `grounding_dino` | `""` | 用户自备路径，不下载、不进仓 |

SKU 级覆盖：`skus.<sku>.name / persona / style / emotion_allow / action_allow`。
桌宠级覆盖（优先）：`skus.<sku>.pets.<stem>.name / persona / chat`；
没写的字段回落到 SKU 级，再回落到全局 `chat`。

---

## 6. 硬约束（改代码前必读）

1. **唯一状态源**：blink / expr / gaze / bubble 只由 `arbiter.resolve()` 决定，写入只走 `arbiter.request()`。
2. **保护文件零 diff**：`anim.py`、`arbiter.py`、`manifest_io.py`、`manifest.schema.json`、`effect_table.json`、`expr_state.py`、`.github/workflows/`。
   断言基线是 `tests/test_sway_fields.py::_PROTECTED_SHA256`（**SHA256**）；`c14c92c…` 是 git blob SHA-1，不是断言哈希。改动需单独授权。
3. **写盘闸门**：仓库内素材 / manifest 必须走 `upgrade_core.commit_changes()`；新建期源图走 `_save_source()` 例外；用户层数据（memory / usage / chat_history / model_profiles）各自 tmp + `os.replace`、0600，memory / chat_history 按桌宠（`<sku>--<stem>`）隔离。
4. **默认零网络**：AI、MCP、云办公、语音、开会、用量全部默认关；`chat.search` 是第五个独立开关，默认 `false`，不得与 `chat.enabled` 合并。
5. **不打包权重**：SAM2 / GroundingDINO 只解析用户自备路径。
6. **表情边界**：`joy/sleepy/angry/sad/shy` 是覆盖层键，不注册新 STATES；缺覆盖层图时按 `OVERLAY_FALLBACK` 降级到基态（joy/shy→smile、sleepy/sad→half、angry→surprise），AI 可选项仍走 `derive_allowed()`；时间轴「半眼」列只写 manifest `half`，不新增状态；AI 表情默认不画嘴角弧。
7. **MCP 边界**：一进程一只宠；`ask_pet` 阻塞 stdio、只读问答、写聊天记录与用量。
   六个工具中只有前五个属于 v0.2.2 授权；第六个 `ask_pet` 是 2026-11-23 批次按用户
   “加，默认关闭”新增，归属 **UB-09 / `local_unreviewed`**（见 PROJECT_STATUS §1.5、§6）。
   它只读、不写盘、不 exec、不改状态，且需 `chat.enabled` 与 `mcp.allow_ask` 同时为真；
   push 前必须单独复核这条安全边界，**不能当成 v0.2.2 五工具授权的延展**。
8. **动作执行**：永远 argv 列表 + 白名单 id，不拼 shell。
9. **渲染约定**：固定世界（缩放只改镜头）；`build_gaze_geos` / `gaze_frame` 只可渐进接管；`opaque()` cover 只铺真眼并集；`idle_ms` 不短于 2.5s。
10. **记忆治理边界**：`memory_ui.py` 同时查看 / 编辑 / 删除 `memory_store` 的「记住…」条目与 `memory_writer` 的 episodes，仍只动 `~/.config/desktop_pet/` 下 0600 文件；写入由「记住…」（`ChatWorker` 统一落盘）、自动记忆开关或治理窗口的显式操作触发，不新增状态源、不碰 manifest / arbiter。入口：桌宠空间卡片「AI → 记忆…」与桌宠右键「长期记忆…」。
11. **文档阅读边界**：`doc_reader.py` 只读用户手动点选的单个本地文件（`.txt/.md/.json/.csv/.py/.docx` 等，不含 PDF / 旧 `.doc`），不联网、不写盘、不缓存，正文截断到 6000 字；会议窗口只把文本拼进当次问题，不写会议历史、不改状态源。正文会随提问发送给已配置的模型接口。
12. **会议联网边界**：会议窗口的「联网」只对 `chat_provider.SEARCH_HOSTS`（目前仅腾讯 TokenHub）写 `web_search_options.enable`，其余接口跳过、不硬塞字段；TokenHub 还需控制台开通插件才会真搜。开关默认关，且不改全局 `chat.search`。提示词始终带「实时信息无来源就说不知道」，防止拿气候常识冒充预报。

**发布口径**：R0 起按**批次制**发布（每批 feat + test 同 commit，docs 单独一批），不是早先的 feat / test / docs 三段制；annotated tag 的对象 id 与它指向的 commit 分开记，不得混用。

---

## 7. 缺口 / 条件 / 授权 / 不做（摘要）

完整证据见 PROJECT_STATUS.md §2。

> **ID 同源**，不需要映射表：`FEAT-*` 在 PROJECT_STATUS §1，`TIER1-*` §2.2，
> `COND-*` §2.3，`AUTH-*` §2.4，`WF-*` §2.5，`ISSUE-*` §3。本文的 `COND-03`
> 就是那边的 `COND-03`。旧版 `PART-*` 已废弃，现无 `PEND-*` / `BLOCK-*` 命名空间，
> 看到这三个前缀一律视为过期口径。

**真正没做完（2）**

- `TIER1-01`：系统钥匙串只有 `keyring.get_password()` 读，缺写入/删除/迁移。
- `TIER1-02`：路由调用点已接，缺路由配置 UI 与“推理模型写参数 + 快模型做视觉”的编排。

**等条件（6）**：A-1~A-4 真素材标定、W5/W2 评测、真干净 venv、C-1 触发、182MB LFS、`pymatting` 可选依赖。

**等授权（0）**：原 5 条已按用户 2026-11-25 的明确授权落地为核心模块（UB-15）：
云收件箱轮询/白名单执行/回执（`cloud_inbox.py`）、文本引导框选（`ai_cut_box.py`）、
表情别名表（`expr_alias.py`）、运行时多 Agent 讨论（`multi_agent_runtime.py`）、
受约束表情选择（`ai_expression.py`）。**形态调整**：AUTH-03 不新增 STATES，
只做别名；AUTH-05 只在 5 个覆盖层键内选择，且**不设独立入口**——对话回复自带
`emotion`，`pet_window` 直接交给 `arbiter.request("interaction", "expr")`。
全部默认关；其余界面入口已接
（pet_window：云办公收件箱 / 表情别名，ui_app：文本引导框选 /
多 Agent 讨论），未验收。

**明确不做（10）**：`partial_text` 二次绘制、arbiter 加 `agent:2`、首期同步 PetPreview、权重回仓、预防性改 workflow、批量补 socket、修订号纳入 `_pet_key`、云办公自动执行/回执、AI 自由生成状态名、原生 Wayland 定位。

> 常见错误：把“等条件/等授权/不做”当成待办重新排期。这三类不是欠账。

---

## 8. 代码地图

| 想改什么 | 先看 | 验证 |
|---|---|---|
| 抠图 / 去背 / 边缘 | `cutout_to_pet.py`（`build_one`、`matting_alpha`） | `pytest -k cut` |
| 眼睛 / 眨眼 / 视线 | `anim.py`（`build_gaze_geos`、`gaze_frame`） | 目检 + `pytest` |
| 表情 / 半眼 | `expr_state.py`（`STATES`、`_lid_shutter`） | `pytest -k expr` |
| 桌宠窗口 / 物理 | `pet_window.py` | 目检 + 运行时测试 |
| 待机编排 | `effect_table.json` + `effect_director.py` | `pytest -k director` |
| 对话 / 人设 / 路由 | `chat_contract.py` → `chat_provider.py` → `chat_worker.py` | `pytest -k chat` |
| Agent 循环 | `agent_core.py`、`agent_bridge.py` | `pytest -k agent` |
| 多 Agent 扇出 | `multi_agent.py`、`multi_agent_ui.py` | `pytest -k multi` |
| MCP / Trae | `mcp_stdio.py`、`mcp_office.py`、`.trae/mcp.json` | `pytest -k mcp` |
| 中间帧 | `frame_redraw.py`、`expr_frames_build.py` | `pytest -k frame` |
| 聊天记录 / 模型配置 | `chat_history_*`、`model_profiles.py` | 对应 `test_v03*` |
| 密钥 | `secrets_store.py` | `pytest -k secret` |
| 云收件箱（UB-15） | `cloud_inbox.py`、`auth_ui.py`（CloudInboxDialog） | `tests/test_cloud_inbox.py`、GUI 冒烟 |
| 文本引导框选（UB-15） | `ai_cut_box.py`、`auth_ui.py`（TextGuideDialog） | `tests/test_ai_cut_box.py`、GUI 冒烟 |
| 别名 / 受约束表情（UB-15） | `expr_alias.py`、`ai_expression.py`、`auth_ui.py` | `test_expr_alias.py`、`test_ai_expression.py`、GUI 冒烟 |
| 运行时多 Agent 讨论（UB-15） | `multi_agent_runtime.py`、`multi_agent_ui.py`（Discuss） | `tests/test_multi_agent_runtime.py`、GUI 冒烟 |

`ui_app.py` 已 7400+ 行，是单窗口主界面；改动前先搜函数名，不要整文件重排。

---

## 9. 未审批次与 push 门槛

`origin/main` 基线 415 passed，当前 561（+146）。15 个批次（UB-01~UB-15）全部：

- 未 push、未验收；
- 对应 28 条 FEAT 标为 `local_unreviewed`；
- 保护 7 项已实测零 diff，SHA256 与 frontmatter 一致。

push 前必须一次跑完：

1. 真干净 venv（五包 + `MPLBACKEND=Agg` + PyQt6 为 `ModuleNotFoundError`），记录 passed/skipped；
2. 全量 `pytest -q` 复测；
3. 保护 7 项零 diff + SHA256 断言通过；
4. **交付物逐项 `git add`**（显式路径，禁用 `git add -A`）：`.trae/mcp.json`、12 个新增
   `*.py`（含 `auth_ui.py`）、**13 个**新测试文件、`docs/PROJECT_STATUS.md`；7 条 tag 不动；
   - **`docs/images/` 不纳入**：本地截图暂存，按既有口径保持未跟踪、不提交也不删除
     （见 `HANDOFF_V011.md`、`ASSETS.md`）；也不要写进 `.gitignore`——它会让
     `git status` 假装干净，掩盖真正该收的未跟踪项；
5. 补 UB-01~UB-15 批次回执（授权、边界、未接线项）；UB-15 必须写明 5 个模块
   **界面入口已接（pet_window 三项 / ui_app 两项），但运行时真实 E2E 未验收**，
   不能按“功能已上线”验收；
6. 一次 push，回执给新 `origin/main`、commit 列表、Go/No-Go、未并项。

---

## 10. 下一个对话建议做的顺序

1. `COND-03` 已于 2026-11-25 用真干净 venv 实测关闭（543 + 1 skipped），不必重跑；
   push 时再跑一次留证即可；
2. 补 UB 汇总回执，把 28 条 `local_unreviewed` 逐批定性，优先 UB-15（5 个新模块）；
3. 若要继续动代码：`TIER1-01` / `TIER1-02`，或给 UB-15 接入口
   （云收件箱菜单、文本引导框选入口、多 Agent 讨论入口）；AI 表情已并入
   对话流程（`emotion` 直接驱动），不再单独接入口；
4. 仍不捡 `WF-*`；`AUTH-*` 已落地，不再按“等授权”排期。

---

## 11. 文档索引

| 文档 | 用途 |
|---|---|
| [PROJECT_STATUS.md](PROJECT_STATUS.md) | 状态真相源：六档、69 FEAT、缺口证据 |
| 本文 | 交接入口：怎么跑、约束、代码地图 |
| `HANDOFF_AI_MOTION.md` | AI 生成动作/表情与中间帧 |
| `HANDOFF_SWAY.md` | 发缕摆动 |
| `HANDOFF_MOUTH_OVERLAY.md` | 嘴型覆盖层 |
| `HANDOFF_UPGRADE.md` | 能力补全向导 |
| `HANDOFF_MCP_OFFICE.md` | MCP / 云办公 |
| `HANDOFF_TRAE_MCP_SMOKE.md` | Trae 联调步骤 |
| `HANDOFF_V0_2.md` / `HANDOFF_V0_3.md` | 历史版本边界（已删入口以现码为准） |
| `persona_optimize_prompt.md` | 配置期「人设蒸馏器」提示词；不进运行时 |
| `CHANGELOG.md` | 版本变更流水 |

---

## 12. 一句话总结

**素材是数据、渲染是通道、行为是编排；AI 是可选外设。**
新功能优先组合已有通道；不新增依赖、不打包权重、不绕过写盘闸门；
状态只认六档，`local_unreviewed` 不算完成也不算欠账。
