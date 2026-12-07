---
doc: project-status
project: Desktop-Pet-Cutter-Generator
generated_at: 2026-12-05
source_of_truth: code + tests, not roadmap
status_enum: [released_reviewed, local_unreviewed, open_tier1, waiting_conditions, waiting_authorization, wont_fix]
branch_state: committed_local_unpushed
review_state: released_v0_5_0
local_head: 668d6de      # 功能 + 首版文档提交；本文件订正提交紧随其后，实际 HEAD 用 git log -1；本地领先 origin/main 共 10 个 commit 未推送
baseline:
  scope: release_v0_5_0
  scope_note: "v0.5.0 功能提交 5a79e7c；文档回执提交 a838e88 并打 annotated 标签 v0.5.0。状态真源以 main 最新 docs 提交为准（前一批 fa62633，本批见 git log -1），不以 v0.5.0 tag 为准；按 tag clone 得到订正前快照。"
  origin_main: a838e88
  head: a838e88
  head_note: "v0.5.0 文档回执提交；查看当前提交用 git log -1，查看版本用 git describe --tags。"
  tags: 10
  tags_remote: 10
  correction_2026_12_04: "v0.5.0 tag 现值指向 c583837（tag 对象 a552c372…），a838e88 为其祖先；origin/main = 4f43420；本地 / 远端各 12 个 tag（含 v0.6.0→294d2a2、v0.6.1→123c5c0）。上方 origin_main / head / tags 为 v0.5.0 时点快照，现值以 docs/V0_5_STATUS.md 为准。"
  protected_since: v0.4.0
  protected_hash_algo: sha256
  protected_note: "断言基线是 tests/test_sway_fields.py:_PROTECTED_SHA256（SHA256）；manifest_io.py / manifest.schema.json 于 v0.3（33264c4）按授权重订；expr_state.py 于 7531ff3 恢复零字节保护。c14c92c… 是 git blob SHA-1，不是断言哈希。"
  protected_hashes_sha256:
    anim.py: c20598180ab41f834adf824e26875c85c16d7030aa27e01814803bddde4da85a
    arbiter.py: 08d812e95dc46d01e3f31d02fb72bb8b15a7bd7fb6cb02539fda8b3c35a0497d
    manifest_io.py: 7f412d175eb5d95f68f387351757d8814b92c26b63c9485ee9e27ff54e3459b9
    manifest.schema.json: 216f0099bb7ecdb64ab5a8fe033067dc5ec33133c9e5e7a8c1598c42e74b8de4
    effect_table.json: 1b4c293778c5c59fd72e435f7f5cd438207c028d1bb23c42abf3ebadff6eb983
    expr_state.py: ca4e6ee9ab087474b901c35712a09545657a52061395b65e618729fe4b7ba638
  workflow_sha256: 2f1b3cd6b663b87cf373386ec417e92385e342baf08995e908774bf2c3314b3a
tests:
  source: "QT_QPA_PLATFORM=offscreen python3 -m pytest -q"
  verified_at: 2026-12-05
  measured_at: "668d6de 时点快照（离屏 + 干净 venv）；e87977c 之后未复测"
  passed: 862            # 668d6de 时点快照（离屏，含 GUI 用例；B4 10 + B5 12）；e87977c 后未复测
  gui_passed: 64         # test_pet_window_mouth.py + test_v032_meeting.py + test_v050_gui.py
  qtfree_env: "668d6de 时点：真干净 venv /tmp/petvenv_c1（Python 3.10.12，CI 五包，无 PyQt6；import PyQt6 → ModuleNotFoundError）：MPLBACKEND=Agg 下 830 passed / 9 skipped / 0 failed。9 个 skip 节点：test_pet_window_mouth:17（1）、test_v050_gui:14（1）、test_v032_meeting:469（1）、:535（2）、:559（1）、:583（1）、:776（1）、:827（1）。C-1 在该时点闭合；e87977c 后未复测。"
  fake_pyqt_sim: "v0.5.0 时点 PYTHONPATH 空 PyQt6 包模拟：768 passed / 5 skipped / 2 failed / 2 collection errors；仅解释 skip 记账差异，不作为验收证据"
  skipped_modules: 2     # 干净 venv 下两个模块级 skip：test_pet_window_mouth / test_v050_gui
  delta_note: "v0.5.2（668d6de 时点）全量 862；B4 印象层 10 项 + B5 skill 12 项；保护 7 项零 diff"
  release_receipt: "本地未推送 HEAD 668d6de: 862 passed（离屏）；GUI 64 passed；干净 venv /tmp/petvenv_c1 830/9/0，C-1 当时闭合，后续未复测"
counts:
  unique_features: 73
  origin_main_reviewed: 41   # 1cfa1d7 已放行范围内
  local_unreviewed: 32       # 含 UB-15 的 5 条 AUTH 落地项与 v0.5.2 B4/B5，未审，不计入任何档
  open_tier1: 0              # TIER1-01 / TIER1-02 均已收口，待用户验收
  waiting_conditions: 5
  waiting_authorization: 0   # AUTH-01~05 已按用户授权落地，转为 local_unreviewed
  wont_fix: 10
  issues: 15
tier1_claim_audit: {claimed: 8, landed_or_wired: 6, optional_dep: 1, waiting_auth: 1, true_gap: 0}
protected_files_zero_diff: true
new_python_dependencies: 0
bundled_weights: false
default_network: false
generated_by: ["pytest -q", "PYTHONPATH 屏蔽 PyQt6 的 pytest", "git rev-parse", "git hash-object", "git status --porcelain"]
---

# 项目功能状态（供 AI 阅读）

本文件描述**当前代码实际状态**，不描述愿望。每项都有稳定 ID，便于后续对话直接引用
（例如“修 ISSUE-004”“收 TIER1-02”）。改代码后请同步更新对应行与 §5 计数。

## 0. 阅读约定

- `released_reviewed`：已发布且已验收；`1cfa1d7` 是原 41 项的归档基线。R0 的提交已发布，不代表其余各项已逐批验收。
- `local_unreviewed`：工作树里 +146 测试对应批次，用户未审；**不进入任何一档**，
  既不算已完成，也不算缺口。
- `open_tier1`：真正没做完、且授权内可收口的缺口。
- `waiting_conditions`：等真素材 / 评测 / 干净 venv / 触发条件，不是欠账。
- `waiting_authorization`：已清空；`AUTH-01`~`AUTH-05` 已按授权落地为 `local_unreviewed`。
- `wont_fix`：明确否决或设计边界，禁止作为新任务重新捡回。
- **PART-\* 已废弃**：不再作为独立状态；缺口统一进 `open_tier1`。
- **scope = release_v0_5_0**：本版已提交、打 `v0.5.0` 标签并推送到 `origin/main`
  （功能提交 `5a79e7c`）。交接细节见 `docs/HANDOFF_V0_5.md`。
- “默认关”不代表没实现；只代表配置里默认 `false`，避免默认联网/花钱。

---

### v0.5.2 本地回执（2026-12-05，未推送）

- 功能提交：`15e5b09 feat(memory): 增加印象层四档表达、GHOST 档与本地语义去重`、
  `c506450 feat(skills): 增加可安装可替换的人设与记忆 skill`；文档提交 `668d6de` 独立一批。
- 测试：`QT_QPA_PLATFORM=offscreen python3 -m pytest -q` → **862 passed**
  （668d6de 时点快照；v0.5.0 基线 796 + 历史批次，本批新增 B4 10 项 / B5 12 项；
  e87977c 后未复测）；GUI 64 passed。真干净 venv `/tmp/petvenv_c1`（Python 3.10.12，
  CI 五包，无 PyQt6）在 `MPLBACKEND=Agg` 下 **830 passed / 9 skipped / 0 failed**
  （同为 668d6de 时点），**C-1 在该时点闭合**（此前的 2 failed 已随节点变为 skip）；
  e87977c 后未复测。
- 主要新增：
  - B4 印象层：信任表达四档（`source: code` 查表）、tombstone / GHOST 档、
    本地归一化同义词 + 字符二元组 Jaccard 去重、episodes 语义召回接入 prompt；
    模糊档不泄露新人名 / 日期 / 型号，无命中只回标签 + gist。
  - B5 skill：声明式 JSON（不执行代码）的 `persona` / `memory` skill，
    可安装、卸载、选择与替换；内置 4 个；`agent.json` 新增 `skills` 白名单键，
    AI 面板新增「人设 / 记忆 skill…」入口。默认选中 `persona_form` / `memory_default`。
- 未验证：真实模型下的表达效果、真实用户对话的长期记忆质量；只做了离线单测。
- 保护 7 项（6 个代码文件 + `.github/workflows/tests.yml`）相对 `v0.4.0` 零 diff；
  `build-exe.yml` / `release-exe.yml` 是后续已授权的 Windows 打包新增，不计入基线；
  零新 Python 依赖；默认关 / 零网络边界不变。

---

### v0.5.0 发布回执（2026-12-01）

- 功能提交：`5a79e7c feat(v0.5.0): 增加性格形式层、记忆写回管道与双向关系矩阵`；
  标签：`v0.5.0`（annotated，打在其后的文档回执提交上，对象 id 与指向 commit 分写）。
- 测试：`QT_QPA_PLATFORM=offscreen python3 -m pytest -q` → **796 passed**；
  GUI 60 passed（新增 `test_v050_gui.py` 2 项）。真干净 venv
  `/tmp/petvenv2`（Python 3.10.12，CI 五包，无 PyQt6，`import PyQt6` →
  `ModuleNotFoundError`）在 `MPLBACKEND=Agg` 下为 **768 passed / 7 skipped /
  2 failed**（6 个 skip 条目 / 7 个节点；`test_v032_meeting:535` 含 2 个节点）。
  2 failed 为既有 `test_v032_meeting.py:776/826` 直接 import
  `PyQt6.QtCore`，非本版引入；按 P0-1 选 A 留痕，**C-1 真干净 venv 全绿
  口径本期未闭合**。`PYTHONPATH` 注入空 PyQt6 包的模拟为 768 / 5 / 2 +
  2 collection errors，不作为验收证据。
- HEAD 增量（v0.5.0 tag 之后）：记忆治理 UI 5 项 + v0.5.1 P1/P2/P3 各 2 项，
  离屏全量 **807 passed**、干净 venv **775 passed / 7 skipped / 2 failed**
  （**v0.5.1 历史锚点，沿用未复测**；7 skipped 仍是 6 条目 / 7 节点；
  2 failed 仍是 `test_v032_meeting:776/826`）；状态真源以 main HEAD 为准。
- 保护 7 项零 diff（基线自 `ea591d4` 前移至 `v0.4.0`，工作树与
  `v0.4.0..HEAD` 两条 `git diff --name-only` 均为空），`arbiter.py` 零 diff。
- 主要新增：性格形式层 / 故事层按需注入、记忆 `.raw → 蒸馏 → pending →
  episodes` 管道、双向 0–5 心关系、冲突 / 回升 / 解锁 / 衰减、双向 0 揭短、
  六档口吻、记忆治理「关系」页、席位右键态度 / 调解、导出关系附录。
- 三个开关默认关且彼此独立；全关时 prompt 与 v0.4.0 逐字一致。
- 未验证：真实声卡 / 嘴型同步、Win/mac、真实 TTS、12 席长稳；
  沿 v0.4.0 口径，详见 `docs/HANDOFF_V0_5.md`。

---

### v0.4.0 发布回执（2026-12-01）

- 功能提交：`342ed2f feat(entertainment): 增加语音讨论房间与按形象的语音流水线`；
  标签：`v0.4.0`（打在紧随其后的文档回执提交上）。
- 测试：`QT_QPA_PLATFORM=offscreen python3 -m pytest -q` → **776 passed**；
  GUI 用例 58 passed；离屏冒烟（娱乐窗口、圆形头像、音量/静音、续跑、音色对话框）通过。
- 主要新增：娱乐语音房间、音档/接口按形象隔离、按句合成与缓存、
  克隆预处理与授权确认、嘉宾内置音色、讨论轮数可配、历史导出与续跑、
  圆形头像、逐席静音/音量/试听。
- 同批发布此前的本地批次：记忆治理 UI、文档阅读、联网检索、会议面板接线。
- 未验证：真实声卡播放、Windows/macOS、真实 Qwen3-TTS 合成；
  详细限制与下一步见 `docs/HANDOFF_V0_4.md`。
- 已推送：`ea591d4..2957da3` 推到 `origin/main`，标签 `v0.4.0` 同步推送。

---

## 1. 已实现功能（released_reviewed / local_unreviewed）

> 本节共 73 条 FEAT-*：其中 41 条在 `origin/main` 已放行范围，32 条是本地工作树
> 未审批次（见 §5 `review_split` 与 §6 批次表）。`local_unreviewed` 不计入任何一档，
> 等补回执后再判。

### 1.1 抠图与素材

| id | 功能 | 入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| FEAT-ASSET-001 | 白底图 → 透明 PNG / 无损 WebP / manifest.json | `python3 desktop_pet/launch.py` | `cutout_to_pet.py`, `launch.py` | 多组 `tests/test_*` |
| FEAT-ASSET-002 | 框选主体 + 补点 + 四联预览 + 边缘清理/去白边/缩放 | GUI 主窗口 | `ui_app.py`, `cutout_to_pet.py` | GUI 冒烟 |
| FEAT-ASSET-003 | 眼睛自动检测；失败时手工多边形眼眶 | GUI / `--eyes-only` | `ui_app.py`, `anim.py` | `tests/test_*eye*` |
| FEAT-ASSET-004 | 发缕多边形标注 + 逐区域摆动参数 | GUI 画布 | `ui_app.py`, `anim.py`, `manifest_io.py` | 相关 manifest 测试 |
| FEAT-ASSET-005 | CLI 批量生成 / 多素材 | `launch.py --cli` | `launch.py` | CLI 测试 |
| FEAT-ASSET-006 | manifest v2 读写、原子写、schema 校验 | 全局 | `manifest_io.py`, `manifest.schema.json` | 已保护零 diff |
| FEAT-ASSET-007 | 切割质检（白边 / 阴影 / 软边 / 覆盖率） | 质检报告 | `cut_quality.py` | `test_cut_quality*` |
| FEAT-ASSET-008 | 能力补全向导（本地、不联网） | GUI 向导 | `upgrade_wizard.py`, `upgrade_core.py` | `test_upgrade*` |
| FEAT-ASSET-009 | 新建 SKU 向导 | GUI 向导 | `new_sku_wizard.py` | `test_new_sku*` |
| FEAT-ASSET-010 | SAM2 权重路径解析（用户自备，不下载、不进仓） | `launch.py` | `weights.py` | 权重路径测试 |
| FEAT-ASSET-011 | 文本引导框选主体（command 后端 + 可选 GroundingDINO，默认关） | `cfg["cutout"]["text_guide"]` | `ai_cut_box.py` | `test_ai_cut_box.py`（16） |

### 1.2 编辑器 UI

| id | 功能 | 入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| FEAT-UI-001 | 单窗口画布：缩放、拖动、框选、左右键标点 | 主窗口 | `ui_app.py` | GUI 冒烟 |
| FEAT-UI-002 | 多边形眼眶 / 发缕编辑 | 主窗口 | `ui_app.py` | 相关测试 |
| FEAT-UI-003 | 统一「AI 助手」面板：对话、模型接口、开关、工具入口 | 左上 AI 图标 | `ui_app.py` | `test_v034_ai_panel.py` |
| FEAT-UI-004 | 所有工具窗口可缩放；设置页 / AI 面板可滚动 | 各弹窗 | `ui_app.py` | `test_v036_resizable.py` |
| FEAT-UI-005 | 桌宠空间卡片：召唤、人设、批量删除 | 主窗口空间页 | `ui_app.py` | `test_v038_persona.py` |
| FEAT-UI-006 | 卡片右上角「AI」菜单：绑接口 / 人设 / 聊天记录 | 卡片「AI」 | `ui_app.py` | `test_v039_chat_history.py` |
| FEAT-UI-007 | 聊天记录窗口：按桌宠、关键词过滤、导出 txt/md、勾选删除、清空 | AI 面板 / 桌宠右键 | `chat_history_ui.py`, `chat_history_store.py` | `test_v039*` + 冒烟 |
| FEAT-UI-008 | 多 Agent 扇出窗口：勾选 Agent、逐个进度、取消、报告+冲突 | AI 面板「多 Agent 扇出…」 | `multi_agent_ui.py` | `test_v0310_features.py` |
| FEAT-UI-009 | 表情中间帧窗口：预览、插值、预算检查、删除登记 | AI 面板「表情中间帧…」 | `expr_frames_ui.py`, `expr_frames_build.py` | `test_v0310*` + 临时 SKU 实测 |
| FEAT-UI-010 | AI 面板「高级参数」：重试 / 超时 / Agent 步数 / Agent 命令 | AI 面板底部 | `ui_app.py` | `test_v0310_features.py` |

### 1.3 桌宠运行时

| id | 功能 | 入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| FEAT-PET-001 | 透明置顶窗口；拖动、滚轮缩放、双击暂停 | `pet_window.py` | `pet_window.py` | 运行时测试 |
| FEAT-PET-002 | 呼吸、摇摆、随机眨眼、眨眼计划 | 默认开启 | `anim.py`, `pet_window.py` | 已保护 |
| FEAT-PET-003 | 视线跟随鼠标 | 默认开启 | `anim.py`, `pet_window.py` | 已保护 |
| FEAT-PET-004 | 点击反应、拖拽甩动、重力落地回弹（XWayland） | 默认开启 | `pet_window.py` | 运行时测试 |
| FEAT-PET-005 | 多只同屏、碰撞分离 | `--count` / `--stems` | `pet_window.py` | 运行时测试 |
| FEAT-PET-006 | 唯一状态源 arbiter（blink/expr/gaze/bubble） | 全局 | `arbiter.py` | 已保护 |
| FEAT-PET-007 | 待机效果编排（mood 权重 × 表情/视线/气泡） | 默认开启 | `effect_director.py`, `effect_table.json` | 已保护 |
| FEAT-PET-008 | 说话驱动嘴型三档切档 | 对话时 | `mouth_runtime.py`, `mouth_overlay.py` | `test_mouth_runtime.py` |
| FEAT-PET-009 | 表情覆盖层运行时加载（joy/sleepy/angry/sad/shy；缺图自动降级到基态） | manifest `expr_overlays` | `pet_window.py`, `ai_expression.py`, `mouth_overlay.py` | `test_ai_motion.py`, `test_expr_reachability.py` |
| FEAT-PET-010 | 表情中间帧播放（`expr_frames`，按 hold_ms） | manifest `expr_frames` | `pet_window.py`, `frame_redraw.py` | 相关测试 |
| FEAT-PET-011 | 气泡播报 + 本机动作白名单（打开程序） | 右键 / 对话 action | `action_bridge.py`, `action_dialog.py` | 动作测试 |
| FEAT-PET-012 | TTS 朗读 / ASR 听写（外部命令，默认关，非阻塞） | 右键 / JSON 配置 | `voice_io.py`, `pet_window.py` | 语音测试 |
| FEAT-PET-013 | 按桌宠（SKU + stem）长期记忆 + `remember` 语义 + 治理 UI（查看 / 编辑 / 删除 / 清空，同一 0600 文件，不扩状态源） | 对话 / 空间卡片「AI → 记忆…」/ 右键「长期记忆…」 | `memory_store.py`, `memory_ui.py`, `chat_contract.py` | `test_agent_memory.py` |
| FEAT-PET-014 | 对话：流式气泡、表情、动作、写聊天记录 | 右键「AI 对话…」/ 空间卡片 | `chat_worker.py`, `chat_provider.py` | `test_chat_a1.py` |
| FEAT-PET-015 | 对话优先于随机小对话和动作反馈，不互相顶掉 | 对话期间 | `pet_window.py` | 守卫测试 |
| FEAT-PET-016 | system prompt 注入本地当前时间（含星期） | 每轮对话 | `chat_contract.py` | `test_chat_a1.py` |
| FEAT-PET-017 | 按桌宠（SKU + stem）人设（名字 + persona，写 agent.json） | 空间卡片「人设…」 | `ui_app.py`, `chat_contract.py` | `test_v038_persona.py` |
| FEAT-PET-018 | 配置期微笑几何覆盖层兜底 joy | manifest `smile_geometry` | `pet_window.py`, `completers/smile_geometry.py` | 源码守卫 |
| FEAT-PET-019 | 启动参数：`--sku/--stem/--asset/--count/--stems/--mcp-stdio` | CLI | `pet_window.py` | CLI 测试 |
| FEAT-PET-020 | AI 受约束选表情（仅 5 个覆盖层键，越界回 normal；随对话 `emotion` / `mood_hint` 应用，缺覆盖层图时降级到基态） | 随对话自动应用（无独立入口） | `ai_expression.py`, `pet_window.py` | `test_ai_expression.py`（27）, `test_expr_reachability.py` |
| FEAT-PET-021 | 表情别名表（happy/tired/mad/blue/bashful → 现有键，不新增 STATES） | 模块 API | `expr_alias.py` | `test_expr_alias.py`（12） |
| FEAT-PET-022 | 按 SKU 只读人设卡（封闭白名单 → system prompt persona 段；任务型轻人设 + 元信息隔离 + 输出守卫；`persona.enabled` 默认关） | `~/.config/desktop_pet/persona/<sku>.json` | `persona_card.py`, `chat_contract.py`, `chat_worker.py`, `multi_agent_ui.py`, `pet_window.py` | `test_persona_card.py` |
| FEAT-PET-023 | 眨眼时间轴「半眼」列（写入 manifest `half`，可往返保存；无眼眶 mask 时菜单给启用说明） | 眼睛面板时间轴 / 右键表情菜单 | `ui_app.py`, `pet_window.py` | `test_expr_reachability.py`（3） |

### 1.4 AI 模型与配置

| id | 功能 | 入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| FEAT-AI-001 | 多模型路由（chat / vision / reasoning，默认关） | `routing.enabled` | `model_router.py` | 路由测试 |
| FEAT-AI-002 | 失败重试（默认 0；已吐字不重试）+ UI | AI 面板高级参数 | `chat_provider.py`, `ui_app.py` | 重试测试 |
| FEAT-AI-003 | 用量统计（类别估算，默认关） | `chat.usage_log` | `usage_meter.py` | 用量测试 |
| FEAT-AI-004 | 用量覆盖 `ask_pet` 与多 Agent 扇出 | 自动 | `pet_window.py`, `multi_agent_ui.py` | 源码守卫 |
| FEAT-AI-005 | 密钥解析：env → keyring → 0600 文件 → ai_motion 同 key_env | 自动 | `secrets_store.py` | 密钥测试 |
| FEAT-AI-006 | 已保存模型配置（不存 key，0600 原子写） | AI 面板「保存为配置…」 | `model_profiles.py` | `test_v035_model_profiles.py` |
| FEAT-AI-007 | 按桌宠（SKU + stem）绑定不同接口 / 模型 | 卡片「AI」→ 接口/模型 | `chat_contract.py`, `chat_provider.py`, `ui_app.py` | `test_v0310*` |
| FEAT-AI-008 | 本地 Agent 循环（白名单工具、步数/超时硬停，默认关） | `agent.enabled` | `agent_core.py`, `agent_bridge.py` | Agent 测试 |
| FEAT-AI-009 | LongCat `thinking=disabled` 兼容 + reasoning_content 提示（仅 provider 分支；配置示例仍零模型 ID / 零 host） | 自动 | `chat_provider.py` | LongCat 测试 |
| FEAT-AI-010 | 开会评审：多角色顺序评审、全票才标待人工复核、token 浮层 | AI 标注报告「多角色开会评审」 | `meeting.py`, `meeting_worker.py` | `test_meeting*` |
| FEAT-AI-011 | 云办公事件投递（consent + https + key_env，默认关；只发事件） | 右键「发送办公事件…」 | `cloud_office.py` | 云办公测试 |
| FEAT-AI-012 | AI 生成动作参数 / 表情覆盖层（逐项勾选，统一写盘） | 设置「AI 生成参数…」 | `ai_motion_adapter.py`, `ai_motion_provider.py` | `test_ai_motion.py` |
| FEAT-AI-013 | 修复 AI 表情双嘴：默认不画嘴角弧 | 自动 | `ai_motion_adapter.py` | `test_ai_motion.py` |
| FEAT-AI-014 | AI 标注只读报告 + 保存草案到 manifest | AI 面板「AI 标注报告…」 | `ai_annotate.py`, `annotation_draft.py` | 标注测试 |
| FEAT-AI-015 | 向导 AI 抠图（fake 端到端；默认关） | 能力补全向导 | `ai_generate_*.py` | fake 端到端 |
| FEAT-AI-016 | 云办公收件箱：轮询 + action 白名单执行 + 回执（默认全关） | `cfg["cloud"]["inbox"]` | `cloud_inbox.py` | `test_cloud_inbox.py`（12） |
| FEAT-AI-017 | 运行时多 Agent 多轮讨论（只出文本，不写状态、不写盘；表态识别支持「核对」之后的后置「同意」） | 模块 API | `multi_agent_runtime.py` | `test_multi_agent_runtime.py`（38） |
| FEAT-AI-018 | 服务端联网搜索开关（`chat.search` 默认关；`{field,value}` / profile / SKU / 单只桌宠 / 会议角色可覆盖；桌宠空间 AI 菜单一键 1-token 探测） | `chat.search` / AI 菜单 | `chat_provider.py`, `chat_contract.py`, `meeting.py`, `ui_app.py` | `test_chat_a1.py` |
| FEAT-AI-019 | 记忆印象层：信任表达四档（`source: code`）、GHOST 档、语义去重、episodes 语义召回；模糊档不泄露新人名 / 日期 / 型号 | 自动注入 `[recall]` | `memory_writer.py`, `chat_worker.py` | `test_v052_b4_memory_impression.py`（10） |
| FEAT-AI-020 | 可安装可替换的声明式人设 / 记忆 skill（JSON，不执行代码；内置 4 个；默认选中 `persona_form` / `memory_default`） | AI 面板「人设 / 记忆 skill…」 | `skills.py`, `persona_card.py`, `persona_context.py`, `chat_contract.py`, `ui_app.py` | `test_v052_b5_skills.py`（12） |

### 1.5 MCP / Trae

| id | 功能 | 入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| FEAT-MCP-001 | 标准 MCP stdio：initialize / ping / notifications / tools/list / tools/call | `pet_window.py --mcp-stdio` | `mcp_stdio.py` | `test_mcp_stdio.py` |
| FEAT-MCP-002 | 6 个工具：get_health / get_allowed / get_manifest_item / propose_candidate / notify_bubble / ask_pet | MCP | `mcp_office.py` | `test_mcp_stdio.py` |
| FEAT-MCP-003 | `ask_pet` 用当前 SKU 人设 + 对话模型回答，写历史、冒气泡、记用量 | Trae 调用 | `pet_window.py`, `mcp_office.py` | 源码守卫 |
| FEAT-MCP-004 | `ask_pet` 默认关闭，需 `chat.enabled=true` 且 `mcp.allow_ask=true` | `agent.json` | `chat_contract.py` | 开关组合测试 |
| FEAT-MCP-005 | 项目级 `.trae/mcp.json` 示例：可 `json.load`、含 `--mcp-stdio`、不含任何 key/token 字段 | 仓库根 | `.trae/mcp.json` | `test_trae_mcp_example_is_valid_and_has_no_secret` |

> **六工具出处**：v0.2.2 授权的是五工具白名单。`ask_pet` 于 2026-11-23 批次按用户
> 明确选择“加，默认关闭”新增；它只做只读问答（不写盘、不 exec、不改状态），
> 且需 `chat.enabled=true` 与 `mcp.allow_ask=true` 同时成立。push 前需单独复核这条
> 新增安全边界，不能按 v0.2.2 的五工具授权直接放行。

### 1.6 工程约束

> 本节为工程约束，随 `1cfa1d7` 已放行范围共同生效；状态列只用六档枚举，不再使用
> 旧的完成标记。约束项不是功能档，仅用于判定“是否越界”。

| id | 约束 | 状态 |
|---|---|---|
| FEAT-ENG-001 | 保护文件零 diff：`anim.py` / `arbiter.py` / `manifest_io.py` / `manifest.schema.json` / `effect_table.json` / `expr_state.py` / `.github/workflows/` | released_reviewed |
| FEAT-ENG-002 | 零新 Python 依赖；干净 venv 五包可跑 Qt-free 测试 | released_reviewed |
| FEAT-ENG-003 | 不下载、不打包模型权重 | released_reviewed |
| FEAT-ENG-004 | 默认零网络；AI / MCP / 云办公 / 语音默认关 | released_reviewed |
| FEAT-ENG-005 | 仓库内素材 / manifest 产物统一走 `upgrade_core.commit_changes()`；新建期源图走 `_save_source()` 例外；用户层运行时数据（memory / usage / chat_history / model_profiles）各自 tmp + `os.replace`、0600，不走仓库闸门 | released_reviewed |

---

## 2. 未完成 / 部分完成

### 2.1 八条缺口口径逐条复核（以当前源码为准）

> 结论：8 条里 5 条已落地或已接线、1 条是可选依赖已实现、0 条待单独授权，
> 真正未收口 2 条。入口存在 ≠ 能力接通，下面逐条给证据；如果你运行的是另一个
> 工作树副本，以现场为准。

| 原口径 | 当前源码事实 | 判定 | 证据 |
|---|---|---|---|
| 整帧重绘 + 中间帧 | `frame_redraw.py` 已存在；首次烘焙、tick 只切索引；`expr_frames` 可选字段 | **已落地，不欠** | `docs/CHANGELOG.md:162`、`docs/HANDOFF_AI_MOTION.md:175` |
| ① AI 标注保存按钮未加 | 报告弹窗已有「保存草案到 manifest」按钮，调用 `save_draft()`；仅载入已保存桌宠时可用 | **已接线**；若按钮灰显，是“先点修改载入”交互问题 | `ui_app.py:6402`、`ui_app.py:6553` |
| ③ Agent 只在配置期，不进运行时 | `ChatWorker.run()` 在 `agent.enabled && max_steps>1` 时走 `_run_loop`；`surface=agent_stdio` 也走 `agent_bridge` | **已接线，默认关**；未做默认启用 / 自动执行 | `chat_worker.py:136-137`、`chat_provider.py:113-121` |
| ⑤ 云办公无 UI 调用方 | 右键菜单「发送办公事件…」调用 `send_event`；AI 面板有「云办公状态…」 | **已接线**；仍只发事件、不自动执行、不回传 | `pet_window.py:1866`、`pet_window.py:1531`、`ui_app.py:1356` |
| 系统钥匙串存取未实现 | 原只有 `keyring.get_password()` 读；v0.5.1 `c13fc86` 补 `set_password` / 删除 / 0600 文件迁移 + 模型接口内嵌 UI | **已收口（TIER1-01）**；代码与测试已落地，待用户验收 | `secrets_store.py`、`ui_app.py`、`tests/test_v051_keyring_write.py` |
| 文本引导切割未接线 | `ai_cut_box.py` 已存在（命令后端 / 可选 GroundingDINO 惰性 import）；设置页「文本引导框选…」只读预览框 | **已接线（AUTH-02）**；真实权重与 CUDA 需用户环境，不下载 | `ai_cut_box.py`、`auth_ui.py`、`ui_app.py` |
| Alpha matting 没做 | `matting_alpha()` 优先 `pymatting`，缺依赖时回退腐蚀/羽化 | **已实现（可选依赖）**；缺的是装依赖与真素材标定 | `cutout_to_pet.py:69-89` |
| 多模型路由只做一半 | `resolve_route` / `task_model` 调用点已在；v0.5.1 补 `route_receipt` 回执、AI 面板「多模型路由…」配置弹窗，以及 AI 标注「vision 出候选 → reasoning 整理草案」编排 | **已收口（TIER1-02）**；代码与测试已落地，待用户验收 | `model_router.py`、`ai_annotate.py`、`ui_app.py`、`tests/test_v051_tier1_02.py` |

### 2.2 open_tier1（真正没做完，授权内可收口）

| id | 项 | 现状 | 还差 | 证据 |
|---|---|---|---|---|
| — | （无） | — | — | — |

> TIER1-01（钥匙串写入 / 删除 / 0600 迁移）已于 `c13fc86` 以 feat+test 收口。
> TIER1-02（多模型路由完整收口）已在当前工作树以 feat+test 收口：新增
> `route_receipt` 按任务回执、AI 面板「多模型路由…」弹窗、AI 标注
> 「vision 出候选 → reasoning 整理草案」编排；默认关、不新增依赖。
> 两项均未经用户逐条验收，转 `local_unreviewed` 待验收，不计入 §1 的 73 条
> FEAT 计数。`open_tier1` 现为 0。

### 2.3 waiting_conditions（等条件，不是欠账）

| id | 等什么 | 不阻塞项 |
|---|---|---|
| COND-01 | A-1~A-4 真素材人眼标定：逐张点真眼、窄侧位移、25° 垂发/衣摆、chevron 图标 | 功能以默认关实验开关交付 |
| COND-02 | W5 / W2 评测：真素材 IoU·F1、软 alpha 保留、socket 转化率、人工返工分钟数 | 阈值不先写死 |
| COND-03 | 真干净 venv 五包 + `MPLBACKEND=Agg`（**2026-11-27 已实测：626 passed + 1 skipped**） | 已关闭，不再阻塞 |
| COND-04 | C-1：某次 run 变红且同 commit 干净 venv 全绿才动 ubuntu-24.04 | 不触发就不动 |
| COND-05 | 182MB LFS 孤对象配额处理 | 非发版阻塞 |
| COND-06 | 可选依赖 `pymatting` 安装与真素材边缘标定 | 缺依赖时已有回退路径 |

### 2.4 waiting_authorization（已清空）

> **2026-11-25**：AUTH-01~05 已按用户“都给我实现这些”授权落地为核心模块与
> 界面入口，状态转入 `local_unreviewed`（见 §6 UB-15），待验收。两条形态调整已记录：
> AUTH-03 只做别名表、不改 `expr_state.py`；AUTH-05 只在 5 个覆盖层键内选择。
> 下表保留原始授权理由，不再作为待办。

| id | 项 | 为什么要单独授权 |
|---|---|---|
| AUTH-01 | 公网 / 云 API 常驻、自动执行办公动作、回执回传 | 触碰网络安全与执行边界 |
| AUTH-02 | 真实 GroundingDINO / SAM2 权重路线 | 需用户自备路径、缓存 ignore、CUDA 前提 |
| AUTH-03 | 新增具体状态名 / 动别名表 | v0.3 的结论是“不新增”，不等于批准新增 |
| AUTH-04 | 运行时多 Agent 互讨论 / 协作解题 | 会引入第二份状态源 |
| AUTH-05 | AI 读懂性格后自由生成表情 | B-2 同款单独边界 |

### 2.5 wont_fix（明确不做，禁止作为新任务捡回）

| id | 项 | 原因 |
|---|---|---|
| WF-001 | `partial_text` 二次绘制跳过状态 | 已否决 |
| WF-002 | `arbiter` 加 `"agent": 2` | 唯一状态源 |
| WF-003 | 首期同步 `ui_app.PetPreview` | 已否决 |
| WF-004 | 权重回仓 / 打包模型 | 40M clone、零权重 |
| WF-005 | 预防性改 workflow | C-1 不触发不动 |
| WF-006 | 批量补 socket | 已否决 |
| WF-007 | P1-8 修订号纳入 `_pet_key` | 会退回重建卡顿 |
| WF-008 | 云办公自动执行 / 确认结果回传 | Q4a 裁定不回传 |
| WF-009 | AI 自由生成新状态名 | 动 STATES 需单独边界 + 显式授权 |
| WF-010 | 原生 Wayland 精确定位 / 严格置顶 | 协议不允许客户端摆窗口，也没有 always-on-top；XWayland 已规避 |

---

## 3. 已知问题

| id | 严重度 | 区域 | 现象 | 规避 / 说明 | 文件 |
|---|---|---|---|---|---|
| ISSUE-001 | medium | 平台 | 原生 Wayland 下窗口不能定位，也没有 always-on-top：惯性/落地回弹失效，置顶不保证 | 启动自动切 xcb 并按 `_NET_WM_STATE_ABOVE` 复核；显式 wayland 则无回弹、不保证置顶 | `pet_window.py` |
| ISSUE-002 | low | 运行时 | 矩形命中区，透明角落也能拖动 | 设计如此，未做逐像素命中 | `pet_window.py` |
| ISSUE-003 | medium | 素材 | 浅色瞳孔 / 刘海遮挡 / 侧脸时自动眨眼检测失败 | 手工多边形眼眶或关眨眼 | `anim.py`, `ui_app.py` |
| ISSUE-004 | low | 素材 | 无 `pymatting` 时半透明发丝偏硬 | 安装可选依赖或先精修 | `cutout_to_pet.py` |
| ISSUE-005 | low | 素材 | mask 含投影会带暗边 | 重分割或单独阴影层 | `cutout_to_pet.py` |
| ISSUE-006 | low | 素材 | 单张照片无背面，大幅动作会穿帮 | 需 inpainting / 分层 | 设计边界 |
| ISSUE-007 | low | 渲染 | 单眼 wink 与整帧闭眼观感略有差异 | 已文档化为已知差异 | `pet_window.py` |
| ISSUE-008 | medium | MCP | 一个进程只能管一只宠；`ask_pet` 阻塞 stdio | 多宠配多个 server；回答受超时约束 | `mcp_stdio.py` |
| ISSUE-009 | medium | 扇出 | 自由文本答案几乎必然被判“冲突”，信息噪声大 | 目前只展示，不自动裁决 | `multi_agent.py` |
| ISSUE-010 | low | 扇出 | 取消只阻止后续 Agent，当前请求要等超时 | 状态栏会说明 | `multi_agent_ui.py` |
| ISSUE-011 | low | 测试 | 干净 venv 无 PyQt6，GUI 测试模块被跳过 | Qt-free 逻辑测试仍全跑 | `tests/` |
| ISSUE-012 | medium | 测试 | 无真实 API / 真实权重端到端，只有 fake / 注入 opener | 需要在有 key 的环境手工验 | `tests/` |
| ISSUE-013 | medium | 版本 | 本地已有 10 个 commit 未推送（HEAD 以 `git log -1` 为准） | 已本地提交；push 需用户显式授权 | git |
| ISSUE-014 | low | 中间帧 | 帧预算只查单帧，不查总帧数×体积 | 8 帧上限 + 单帧预算 | `expr_frames_build.py` |
| ISSUE-015 | low | 聊天记录 | 导出固定整个 SKU，UTF-8 纯文本 | 需要可按勾选导出 | `chat_history_ui.py` |

---

## 4. 关键运行时约束（改代码前必读）

1. **唯一状态源**：`arbiter.resolve()` 决定 blink / expr / gaze / bubble；写入只能
   `arbiter.request()`，时间轴用 `set_timeline_blink()`。
2. **保护文件**：`anim.py`、`arbiter.py`、`manifest_io.py`、
   `manifest.schema.json`、`effect_table.json`、`expr_state.py`、
   `.github/workflows/tests.yml` 自 `v0.4.0` 零 diff（工作树与 `v0.4.0..HEAD` 两条校验均为空）；
   `build-exe.yml` / `release-exe.yml` 是后续已授权的打包 workflow 新增，不属于该基线。改动需单独授权。
   断言基线是 `tests/test_sway_fields.py::_PROTECTED_SHA256`（SHA256），逐文件值见
   frontmatter。`manifest_io.py` / `manifest.schema.json` 的 SHA256 在 `33264c4`
   按授权同 commit 重订；`expr_state.py` 自 `7531ff3` 恢复零字节保护。
   `c14c92c…` 是 git blob SHA-1，不是断言哈希，两者不可混用。
3. **写盘闸门**：仓库内素材 / manifest 写入走 `upgrade_core.commit_changes()`；
   新建期源图走 `_save_source()` 例外。用户层运行时数据（memory / usage /
   chat_history / model_profiles）各自 tmp + `os.replace`、0600，不写进 assets/。
   本批桌宠记忆和聊天记录分别写到 `memory/<sku>--<stem>.json`、
   `chat_history/<sku>--<stem>.json`；旧 `custom.json` 在治理窗口独立保留。
4. **默认零网络**：AI 对话、MCP、云办公、语音、开会、用量记录默认关；
   `chat.search`（服务端）和 `chat.web_search`（应用侧）分别默认 `false`，互不合并；
   `ask_pet` 还需 `mcp.allow_ask=true`。
5. **不打包权重**：SAM2 / GroundingDINO 只解析用户自备路径，不下载、不进仓。
6. **表情边界**：`joy/sleepy/angry/sad/shy` 是覆盖层键，不注册新 STATES；
   缺覆盖层图时按 `OVERLAY_FALLBACK` 降级到基态（joy/shy→smile、
   sleepy/sad→half、angry→surprise），AI 输出仍走 `derive_allowed()` 白名单；
   时间轴「半眼」列只写 manifest `half`，不新增状态；
   AI 表情默认不画嘴角弧，避免双嘴。
7. **测试基线**：v0.5.2 离屏全量为 `862 passed`（GUI 64，668d6de 时点快照）；
   干净 venv `/tmp/petvenv_c1`（无 PyQt6，`MPLBACKEND=Agg`）为 `830 passed /
   9 skipped / 0 failed`（同为 668d6de 时点），**C-1 在该时点闭合**；e87977c
   之后未复测。新基线需在干净工作树固定 commit 重跑离屏与干净 venv 后再立，
   并以实际复测为准同步更新 frontmatter 和 §5。

---

## 5. 机器可读摘要

> 历史快照（2026-12-05）：baseline 指向本地未推送批次（写作 HEAD `668d6de`，本订正提交后以
> `git log -1` 为准；当时领先 `origin/main = b08954c` 共 10 个 commit）；v0.5.0 时点快照与 tag 现值见 `correction_2026_12_04`。
> 当前 `origin/main` 已前进，本块仅作 668d6de 时点留痕；新基线待干净工作树重测后另立。

```json
{
  "project": "Desktop-Pet-Cutter-Generator",
  "date": "2026-12-05",
  "baseline": {"origin_main": "b08954c", "head": "668d6de", "tags": 10, "tags_remote": 10, "worktree": "clean",
               "local_head": "668d6de（本文件订正提交后以 git log -1 为准）", "commits_ahead": 10, "pushed": false},
  "tests": {"source": "QT_QPA_PLATFORM=offscreen python3 -m pytest -q", "verified_at": "2026-12-05",
            "measured_at": "668d6de 时点快照（离屏 + 干净 venv）；e87977c 后未复测",
            "passed": 862, "gui_passed": 64,
            "clean_venv": "830 passed / 9 skipped / 0 failed（/tmp/petvenv_c1，Python 3.10.12，无 PyQt6，MPLBACKEND=Agg；668d6de 时点）",
            "c1_status": "668d6de 时点已闭合：0 failed；9 个 skip 节点为 GUI 模块与既有 PyQt6 依赖用例；e87977c 后未复测",
            "fake_pyqt_sim": "v0.5.0 时点模拟 768 passed / 5 skipped / 2 failed / 2 collection errors；非验收证据",
            "failed": 0, "skipped_gui_modules": 2, "release_receipt": "668d6de 时点：862 passed（离屏）/ GUI 64；干净 venv 830/9/0；C-1 当时闭合，后续未复测"},
  "counts": {"unique_features": 73, "origin_main_reviewed": 41,
             "local_unreviewed": 32, "open_tier1": 0,
             "waiting_conditions": 5, "waiting_authorization": 0,
             "wont_fix": 10, "issues": 15},
  "tier1_claim_audit": {"claimed": 8, "landed_or_wired": 6,
                        "optional_dep": 1, "waiting_auth": 1, "true_gap": 0},
  "review_split": {
    "released_reviewed": "§1 中未列入 local_unreviewed_ids 的其余 41 条",
    "local_unreviewed_ids": ["FEAT-UI-003", "FEAT-UI-004", "FEAT-UI-005",
      "FEAT-UI-006", "FEAT-UI-007", "FEAT-UI-008", "FEAT-UI-009", "FEAT-UI-010",
      "FEAT-PET-014", "FEAT-PET-015", "FEAT-PET-016", "FEAT-PET-017", "FEAT-PET-018",
      "FEAT-AI-004", "FEAT-AI-005", "FEAT-AI-006", "FEAT-AI-007", "FEAT-AI-009",
      "FEAT-MCP-001", "FEAT-MCP-002", "FEAT-MCP-003", "FEAT-MCP-004", "FEAT-MCP-005",
      "FEAT-ASSET-011", "FEAT-PET-020", "FEAT-PET-021", "FEAT-PET-023", "FEAT-AI-016", "FEAT-AI-017", "FEAT-AI-018",
      "FEAT-AI-019", "FEAT-AI-020"]
  },
  "default_off": ["chat", "chat.search", "chat.web_search", "mcp.ask_pet", "cloud", "cloud.inbox", "voice", "routing", "agent",
                  "multi_agent", "meeting", "chat.usage_log", "cutout.text_guide", "ai_expression"],
  "protected_zero_diff": ["anim.py", "arbiter.py", "manifest_io.py", "manifest.schema.json", "effect_table.json", "expr_state.py", ".github/workflows/"],
  "protected_hash_algo": "sha256",
  "protected_hashes_sha256": {
    "anim.py": "c20598180ab41f834adf824e26875c85c16d7030aa27e01814803bddde4da85a",
    "arbiter.py": "08d812e95dc46d01e3f31d02fb72bb8b15a7bd7fb6cb02539fda8b3c35a0497d",
    "manifest_io.py": "7f412d175eb5d95f68f387351757d8814b92c26b63c9485ee9e27ff54e3459b9",
    "manifest.schema.json": "216f0099bb7ecdb64ab5a8fe033067dc5ec33133c9e5e7a8c1598c42e74b8de4",
    "effect_table.json": "1b4c293778c5c59fd72e435f7f5cd438207c028d1bb23c42abf3ebadff6eb983",
    "expr_state.py": "ca4e6ee9ab087474b901c35712a09545657a52061395b65e618729fe4b7ba638"
  },
  "workflow_sha256": "2f1b3cd6b663b87cf373386ec417e92385e342baf08995e908774bf2c3314b3a",
  "scope": "release_v0_5_0 + v0.5.2 本地批次",
  "review_state": "released_v0_5_0",
  "commit_state": "committed_local_unpushed",
  "top_blockers": ["本地 10 个 commit 未推送，push 需用户显式授权"]
}
```

---

## 6. 未审功能批次汇总（授权与三档状态回执仍待补）

`origin/main` 已由 `1cfa1d7` 推进到 `ea591d4`（C0–C9 共 10 个 commit），
R0 的发布回执为系统 646 passed、干净 venv 627 passed + 1 skipped。UB-01~UB-15 的代码已按批次推送，但
**授权依据与三档状态回执仍未逐批补齐**，所以对应 `FEAT-*` 继续标
`local_unreviewed`：代码 / 入口 / 测试存在，不代表用户已逐字验收，也不计入
§2 任何一档。补完回执后才转 `released_reviewed`。

### 6.1 R0 发布口径（2026-11-27）

- **批次制**：本轮是「每批 feat + test 同 commit，docs 单独一批（C9）」，
  不是早先的 feat / test / docs 三段制；后续核对请按批次看，不要拿三段制套。
- **tag 分写**：annotated `v0.3.3` 的对象 id 是 `21504406…`，指向 commit
  `ea591d4`；对象 id 与 commit 不得混用。旧 7 条 tag 未动，现共 8 条。
- **发布范围**：`origin/main = ea591d4`，本批记忆治理 UI 与文档订正仍未
  commit / 未 push。

### 6.2 R0 四条补钉（已核实）

1. **人设头号断言**：`test_three_voices_still_converge_in_one_round` 与
   `test_three_cards_reach_prompt_and_still_converge_in_one_round` 单跑 2 passed；
   四题（1+1 / 2+2 / 2+3 / 佩奇四岁）× 三种口吻（sharp / warm / calm），
   每题 `converged=True`、`rounds==1`、`calls==3`、`conflicts==[]`；后者逐次断言
   进 prompt 的内容含 `[persona]`，防「卡加载了却没注入」的假绿。
2. **联网搜索默认态**：`chat.search` 默认 `false`，是第五个独立开关，与
   `chat.enabled` 互不合并；未开启时 `_search_spec()` 返回 `None`、请求体不带
   搜索字段。`default_off` 已补 `chat.search`。
3. **`ask_pet` 出处**：v0.2.2 授权的是五工具白名单；第六个 `ask_pet` 于
   2026-11-23 按用户「加，默认关闭」新增。需 `mcp.allow_ask=true` 且
   `chat.enabled=true` 双开关同时成立，关闭时零请求。
4. **C8 接线范围**：接的是「UI 配置入口 → `chat_worker` → `chat_provider` /
   `agent_core`」与 `cloud_office` 的就绪 / 发送调用点；三档实际为
   **已实现 + 已接线 + 默认关**，不是「未接 UI」。`arbiter.py` 零 diff。
- **干净 venv 口径**：`import PyQt6` → `ModuleNotFoundError`，使用 `MPLBACKEND=Agg`；
  R0 发布回执为 627 passed + 1 skipped，跳过的 `test_pet_window_mouth.py` 含 19 个节点。

| 批次 | 范围 | 主要文件 / 测试 | 授权依据 | 尚未收口 |
|---|---|---|---|---|
| UB-01 | R4 标定文档与图标 | `docs/HANDOFF_*`, `docs/images/`, `ui_assets/chevron_down.png` | R4 方案对话 | 仅文档/图标，无行为 |
| UB-02 | 统一 AI 助手面板 | `ui_app.py`, `test_v034_ai_panel.py` | “把 ai 功能换到 ai 图标里面…” | UI 冒烟，无真实 API |
| UB-03 | 模型配置保存/选择 | `model_profiles.py`, `test_v035_model_profiles.py` | “新增的可以保存下来…” | 无真实联网验证 |
| UB-04 | 工具窗口可缩放 | `ui_app.py`, `action_dialog.py`, 两个向导, `test_v036_resizable.py` | “所有窗口都可调节” | GUI 离屏冒烟 |
| UB-05 | 对话入口补齐 | `ui_app.py`, `pet_window.py`, `test_v037_chat_entries.py` | “说话功能一点没看出来” | 蓝色悬浮按钮后来删除，仅保留菜单/卡片入口 |
| UB-06 | 按桌宠人设 | `chat_contract.py`, `ui_app.py`, `test_v038_persona.py` | “改名改成人设…” | 人设按 SKU + stem 隔离；旧 SKU 级配置作为默认值回落 |
| UB-07 | 聊天记录 | `chat_history_store.py`, `chat_history_ui.py`, `test_v039_chat_history.py` | “加一个历史记录界面” | 按桌宠隔离；无跨桌宠搜索 |
| UB-08 | 对话优先级 / 时间注入 / 菜单精简 | `pet_window.py`, `chat_contract.py`, `action_bridge.py`, `ui_app.py` | 多条连续指令 | 无真实模型复测；移除项需回归 |
| UB-09 | MCP 标准兼容 + `ask_pet` + 示例 | `mcp_stdio.py`, `mcp_office.py`, `.trae/mcp.json`, `test_mcp_stdio.py` | “如何和 trae 对接”“加，默认关闭” | 六工具边界需单独复核；IDE 未联调 |
| UB-10 | 按桌宠绑接口 | `chat_contract.py`, `chat_provider.py`, `ui_app.py`, `test_v0310_features.py` | “按 SKU 绑不同模型接口” | 同 SKU 多只桌宠互不串用 |
| UB-11 | 多 Agent 扇出入口 | `multi_agent_ui.py` | “一次性把三个都做了” | 串行、冲突噪声、当前 Agent 不可中断 |
| UB-12 | 表情中间帧入口 | `expr_frames_build.py`, `expr_frames_ui.py` | “一次性把三个都做了” | 不能自动生成、不删 PNG |
| UB-13 | 本轮增强 | `ui_app.py`, `multi_agent_ui.py`, `chat_history_ui.py`, `pet_window.py`, `test_v0310_features.py` | “把这些功能都给我完善” | 用量仍为估算；无真实 API E2E |
| UB-14 | 状态文档与文档断言 | `docs/PROJECT_STATUS.md`, `tests/test_mcp_stdio.py` | 本文档订正对话 | 文档仍为本地工作树口径 |
| UB-15 | AUTH-01~05 核心与界面落地（5 条） | `cloud_inbox.py`, `ai_cut_box.py`, `expr_alias.py`, `ai_expression.py`, `multi_agent_runtime.py` + `auth_ui.py` / `multi_agent_ui.py`（讨论） + 5 个核心测试文件 | “都给我实现这些” | **界面入口已接**：pet_window 云办公收件箱 / 表情别名，ui_app 文本引导框选 / 多 Agent 讨论；AI 表情不设独立入口，对话回复的 `emotion` 直接交给 `arbiter.request("interaction", "expr")`。未验收；AUTH-03 仅别名表（未动 STATES）；AUTH-02 真实权重需用户环境；云收件箱需真实服务端 |

### 批次回执统一声明（2026-11-23 实测）

- **保护文件零 diff**：`anim.py` / `arbiter.py` / `manifest_io.py` /
  `manifest.schema.json` / `effect_table.json` / `expr_state.py` / `.github/workflows/`
  对 `1cfa1d7` 的 `git diff --name-only` 为空；6 个文件的 SHA256 与 frontmatter 一致，
  `tests.yml` 目录拼接 SHA256 为 `2f1b3cd6…`。
- **共同边界**：UB-01~UB-15 已随 R0 的 C0–C9 push；授权与三档状态回执仍未
  逐批补齐、未验收；默认零网络、零新依赖、零权重；任何仓库内素材 / manifest
  写入仍走 `upgrade_core.commit_changes()`。
- **2026-11-27 复核**：真干净 venv（Python 3.10.12、五包、`PyQt6` 为
  `ModuleNotFoundError`）636 passed + 1 skipped；系统环境 655 passed；保护文件零 diff，
  6 个 SHA256 与 frontmatter 一致。
- **未接线项**：真实 API / 真实模型 E2E 未跑（只有 fake / 注入 opener）；
  IDE 侧 MCP 未联调；`ask_pet` 六工具边界仍需单独复核。
- **落地方式**：R0 已按显式路径逐批纳入（C0–C9），禁用 `git add -A`；
  **`docs/images/` 不纳入**，保持未跟踪（见 `HANDOFF_V011.md`、`ASSETS.md`）。

### R0 发布回执（已完成）

1. 真干净 venv 五包 + `MPLBACKEND=Agg`：发布回执 627 passed + 1 skipped，
   `import PyQt6` 为 `ModuleNotFoundError`。
2. 系统环境 `python3 -m pytest -q`：发布回执 646 passed。
3. 保护 7 项自 `1cfa1d7` 零 diff；SHA256 断言通过（见 frontmatter）。
4. 一次 push 完成：`origin/main = ea591d4`（C0–C9 共 10 个 commit），
   annotated `v0.3.3`（对象 `21504406…` → commit `ea591d4`），现共 8 条 tag。
5. 未并项：主动性、多模态截图仍未开工；记忆治理 UI 本轮单独补接线，
   不扩状态源。
