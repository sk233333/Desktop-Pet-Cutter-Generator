# 项目全景说明（Desktop Pet Cutter / 图片转桌宠）

> 生成日期：2026-12-05（v0.5.2 本地批次快照）
> 依据：`released_v0_5_0` 已发布代码 + 本地未推送的 v0.5.2 批次，代码与测试为准，不描述愿望。
> 详细功能 ID 与逐条证据见 [PROJECT_STATUS.md](PROJECT_STATUS.md)；版本变更见 [CHANGELOG.md](CHANGELOG.md)。
> 订正（2026-12-04）：本文件为 v0.5.0 时点快照。`v0.5.0` tag 现指 `c583837`（对象 `a552c372…`），
> 本地 / 远端各 12 个 tag（含 `v0.6.0 → 294d2a2`、`v0.6.1 → 123c5c0`）；测试、红线与基线口径以
> [V0_5_STATUS.md](V0_5_STATUS.md) 为准。

---

## 1. 一句话定位

把一张白底图片变成透明素材，并生成一只会呼吸、眨眼、看向鼠标、能对话、能开会的桌面宠物。

- 面向用户：不写代码，`python3 desktop_pet/launch.py` 按界面点选即可。
- 面向开发者：素材生产、桌宠运行时、AI 对话、人设/记忆、多 Agent 会议、MCP 工具是分层的。
- 默认零网络：AI 对话、联网搜索、云办公、MCP、语音全部默认关闭，需显式开启。

---

## 2. 当前状态快照

| 项 | 当前值 |
|---|---|
| 分支状态 | 本地领先 `origin/main = b08954c` 共 10 个 commit；**未推送**（HEAD 以 `git log -1` 为准；push 需用户显式授权） |
| 测试 | `862 passed`（668d6de 时点快照；离屏，含 PyQt6 GUI 用例，GUI 64 条；e87977c 后未复测） |
| Qt-free（真干净 venv 实测） | `/tmp/petvenv_c1`（Python 3.10.12，CI 五包，无 PyQt6；`import PyQt6` → `ModuleNotFoundError`）在 `MPLBACKEND=Agg` 下 `830 passed / 9 skipped / 0 failed`（668d6de 时点；**C-1 在该时点闭合，e87977c 后未复测**）。9 个 skip 为 GUI 模块与既有 PyQt6 依赖用例，不是失败 |
| GUI 用例 | 64 条：`tests/test_pet_window_mouth.py` + `tests/test_v032_meeting.py` + `tests/test_v050_gui.py` |
| 保护文件 | 7 项零 diff（`anim.py`、`arbiter.py`、`manifest_io.py`、`manifest.schema.json`、`effect_table.json`、`expr_state.py`、`.github/workflows/tests.yml`）；`build-exe.yml` / `release-exe.yml` 为已授权新增，不属该基线 |
| 新增 Python 依赖 | 0 |
| 仓库内模型权重 | 无，全部用户自备 |
| 默认网络 | 关闭 |

功能计数（PROJECT_STATUS 口径，scope = `release_v0_5_0`）：

- **73** 个功能点 = **41** 已放行 + **32** 本地未审（32 指 `review_split.local_unreviewed_ids` 的 32 个 ID，含 AUTH-01~05 落地项与 v0.5.2 的 B4/B5）；
- `open_tier1 = 0`、`waiting_conditions = 5`、`wont_fix = 10`、`issues = 15` 是**独立的状态 / 问题计数，不与 73 相加**，也不从 32 里扣减；
- 因此不要用 `41 + 32 + 0 + 5` 这种口径汇总；同一个功能可能同时带 `local_unreviewed` 与 `open_tier1` 标记，按 ID 引用，不按数字相加；
- PROJECT_STATUS §1 的 FEAT 表头已同步为「73 条 / 41 + 32」，不再有旧版 69 与 71 的 2 条差异；**仍以 counts 与 `review_split` 的 ID 列表为准**；
- v0.5.0 功能提交 `5a79e7c`、文档回执 `a838e88` 均已推送；clone 后以 `git log -1` 为准。

> **当前阶段判断**：v0.5.0 已发布；v0.5.2（记忆印象层 + 人设/记忆 skill）已本地提交、
> 未推送，正在等用户验收与 push 授权。

---

## 3. 能力地图

### 3.1 素材生产

| 能力 | 入口 | 核心文件 |
|---|---|---|
| 白底图 → 透明 PNG / 无损 WebP / manifest | `launch.py` | `cutout_to_pet.py` |
| 框选主体、补点、四联预览、边缘清理、去白边 | 主窗口 | `ui_app.py`、`cutout_to_pet.py` |
| 眼睛自动检测 + 手工多边形眼眶 | 主窗口 / `--eyes-only` | `ui_app.py`、`anim.py` |
| 发缕多边形标注 + 逐区域摆动 | 画布 | `ui_app.py`、`anim.py` |
| 文本引导框选（命令后端 / 可选 GroundingDINO，默认关） | 设置页 | `ai_cut_box.py` |
| 切割质检（白边 / 阴影 / 软边 / 覆盖率） | 质检报告 | `cut_quality.py` |
| 新建 SKU / 能力补全向导 | GUI | `new_sku_wizard.py`、`upgrade_wizard.py` |

### 3.2 桌宠运行时

| 能力 | 说明 | 核心文件 |
|---|---|---|
| 透明置顶窗口 | 拖动、滚轮缩放、双击暂停、多只同屏 | `pet_window.py` |
| 呼吸 / 摇摆 / 随机眨眼 / 眨眼计划 | 眨眼时间轴支持每只眼独立时刻与「半眼」 | `anim.py`、`ui_app.py` |
| 视线跟随 | 按眼睛位置计算偏移 | `pet_window.py` |
| 点击反应 / 拖拽甩动 / 落地回弹 | Wayland 下自动切 XWayland | `pet_window.py` |
| 唯一状态源 | blink / expr / gaze / bubble 统一仲裁 | `arbiter.py` |
| 待机效果编排 | mood 权重 × 表情 / 视线 / 气泡 | `effect_director.py`、`effect_table.json` |
| 嘴型三档 | 说话时按音量/节奏切嘴型 | `mouth_runtime.py`、`mouth_overlay.py` |
| 表情覆盖层 | `joy/sleepy/angry/sad/shy`，缺图降级到基态 | `ai_expression.py`、`pet_window.py` |
| 本机动作白名单 | 打开程序、播报 | `action_bridge.py`、`action_dialog.py` |
| TTS / ASR | 外部命令，默认关，非阻塞 | `voice_io.py` |

### 3.3 AI 对话与人设

| 能力 | 说明 | 核心文件 |
|---|---|---|
| 流式对话 | 气泡流式显示，结束写聊天记录 | `chat_worker.py`、`chat_provider.py` |
| 人设卡 | 按 SKU 读只读白名单，注入 `[persona]` 短段；默认关 | `persona_card.py`、`chat_contract.py` |
| 长期记忆 | 按 SKU + stem 存储，`remember` 语义触发；可查看 / 编辑 / 删除 | `memory_store.py`、`memory_ui.py` |
| 记忆印象层（v0.5.2） | 信任表达四档（`source: code`）、GHOST 档、本地语义去重、episodes 语义召回；模糊档不编新人名 / 日期 / 型号 | `memory_writer.py`、`chat_worker.py` |
| 人设 / 记忆 skill（v0.5.2） | 声明式 JSON，可安装 / 替换 / 卸载；默认选中 `persona_form` / `memory_default`；不执行代码 | `skills.py`、`persona_card.py`、`ui_app.py` |
| 当前时间注入 | system prompt 带本地日期与星期 | `chat_contract.py` |
| 接口绑定 | 每只桌宠可绑不同 provider / model | `chat_contract.py`、`ui_app.py` |
| 联网搜索 | `chat.search` 默认关，可全局 / profile / SKU / 单只 / 会议角色覆盖 | `chat_provider.py` |
| 搜索探测 | 桌宠空间 AI 菜单一键 1-token 探测，首包即断 | `ui_app.py` |
| 回复健壮性 | 代码块 / 前后说明中的 JSON 可提取；搜索纯文本按中性表情显示 | `chat_contract.py`、`chat_worker.py` |
| 气泡 | 独立置顶小窗，自动换行，默认最多 120 字，停留 3–12 秒自适应 | `pet_window.py` |
| 聊天记录 | 按桌宠过滤、导出、勾选删除、清空 | `chat_history_store.py`、`chat_history_ui.py` |

### 3.4 多 Agent 会议

| 能力 | 说明 | 核心文件 |
|---|---|---|
| 运行时多轮讨论 | 只出文本，不写状态、不写盘 | `multi_agent_runtime.py` |
| 主持人收敛 | 全票同意才结束；支持「核对之后的后置同意」 | `multi_agent_runtime.py` |
| 开会评审 | AI 标注报告的多角色评审、token 浮层 | `meeting.py`、`meeting_worker.py` |
| 会议角色 | 每个角色可单独指定接口、模型、搜索开关 | `meeting.py` |

### 3.5 MCP / 办公

| 能力 | 说明 | 核心文件 |
|---|---|---|
| MCP stdio | initialize / tools/list / tools/call | `mcp_stdio.py` |
| 6 个工具 | get_health / get_allowed / get_manifest_item / propose_candidate / notify_bubble / ask_pet | `mcp_office.py` |
| `ask_pet` | 默认关，需 `chat.enabled` 且 `mcp.allow_ask` | `chat_contract.py` |
| 云办公 | 只发事件、轮询收件箱、白名单执行、回执；默认全关 | `cloud_office.py`、`cloud_inbox.py` |

> 授权出处：v0.2.2 授权的是**五工具**白名单；`ask_pet` 于 2026-11-23 按用户明确选择「加，默认关闭」新增，只做只读问答，需 `chat.enabled` 与 `mcp.allow_ask` 同时成立；push 前需单独复核这条新增安全边界，不能按五工具授权直接放行。

### 3.6 工程约束

- 保护文件零 diff。
- 零新 Python 依赖；干净 venv 五包可跑 Qt-free 测试。
- 不下载、不打包模型权重。
- 默认零网络；AI / MCP / 云办公 / 语音默认关。
- 仓库素材统一走 `upgrade_core.commit_changes()`；用户层运行时数据（memory / usage / chat_history / model_profiles）各自 tmp + `os.replace`、0600。

---

## 4. 架构与数据流

### 4.1 素材生产

```mermaid
flowchart LR
    A[白底图片] --> B[launch.py / ui_app.py]
    B --> C[cutout_to_pet.py]
    C --> D[assets/<sku>/ PNG / WebP / manifest.json]
    D --> E[pet_window.py]
```

### 4.2 对话

```mermaid
flowchart LR
    U[用户输入] --> W[chat_worker.py]
    W --> P[chat_contract.py<br/>人设 + 记忆 + 时间 + 历史]
    P --> H[chat_provider.py]
    H --> API[OpenAI 兼容接口]
    API --> S[流式 chunk]
    S --> B[气泡显示]
    API --> R[最终回复]
    R --> C[clamp: emotion / action]
    C --> A[arbiter]
    A --> X[表情 / 嘴型 / 视线]
    R --> M[聊天记录 / 记忆 / 用量]
```

> 读图约定：流式 chunk 只进气泡显示，**不写状态**；表情 / 嘴型 / 视线等状态仍只由 `arbiter` 收敛。截图输入尚未实现，图中不含该路径。

### 4.3 会议

```mermaid
flowchart LR
    Q[议题] --> M1[角色 1]
    M1 --> M2[角色 2]
    M2 --> M3[角色 3]
    M3 --> H[主持人收敛]
    H -->|全票同意| D[结束]
    H -->|有分歧| M1
    H -->|达到轮次上限| D2[停止并标记分歧]
```

---

## 5. 配置速查（`desktop_pet/agent.json`）

| 键 | 默认 | 作用 |
|---|---|---|
| `chat.enabled` | `false` | 是否允许对话 |
| `chat.provider` / `model` / `key_env` | 空 | 接口与密钥来源 |
| `chat.history` | `10` | 上下文保留轮数 |
| `chat.bubble_chars` | `240` | 气泡最多显示字数（10–400） |
| `chat.bubble_hold_ms` | `0` | `0` = 按字数自适应 3–12 秒；正整数 = 固定毫秒 |
| `chat.search` | `false` | 服务端联网搜索开关；可 `true` 或 `{field,value}` |
| `chat.json_mode` | `object` | 是否要求 JSON 回复；搜索开启时不发送 |
| `persona.enabled` | `false` | 是否注入人设卡 |
| `skills.persona` / `skills.memory` | `persona_form` / `memory_default` | 选择已安装的人设 / 记忆 skill；显式空串 = 关闭 |
| `routing.enabled` | `false` | 多模型路由 |
| `agent.enabled` | `false` | 本地 Agent 循环 |
| `mcp.allow_ask` | `false` | 是否允许 MCP `ask_pet` |
| `cloud.*` | 全关 | 云办公事件与收件箱 |

示例见 [desktop_pet/agent.json.example](../desktop_pet/agent.json.example)。

---

## 6. 近期完成的改动（2026-11-27 批次）

1. **人设卡**：封闭白名单、`[persona]` 短段、输出守卫、`docs/persona_optimize_prompt.md`。
2. **AI 表情降级**：对话 `emotion` / `mood_hint` 的 5 个覆盖层键在缺图时降级到 `smile / half / surprise`，不再整项不可用。
3. **半眼可达性**：眨眼时间轴新增「半眼」勾选列并写入 manifest；无眼眶 mask 时菜单给启用说明而不是整项禁用。
4. **联网搜索**：全局 / profile / SKU / 单只桌宠 / 会议角色覆盖；1-token 探测；搜索时跳过 `response_format`；宽松 JSON 提取 + 纯文本兜底。
5. **气泡与输入**：
   - 「说句话」改为非模态圆角输入框，可拖动、`Esc` 关闭、打开时桌宠不消失；
   - 气泡改为独立置顶窗，自动换行、限宽 320px、屏幕内夹取；
   - 显示上限 `bubble_chars`、停留时间 `bubble_hold_ms`。
6. **会议收敛**：简单四场景（1+1 / 2+2 / 2+3 / 佩奇）仍在**第 1 轮** `converged=True`、各 3 次调用；本次修的是另一类长文场景——「核对段之后单独一句同意」，从原来的 8 轮降到**第 2 轮**收敛，不是对四场景的回退。

---

## 7. 未完成与已知限制

### 7.1 工程欠账（PROJECT_STATUS 已记）

| ID | 项 | 还差 |
|---|---|---|
| TIER1-01 | 系统钥匙串写入 / 删除 / 迁移 | ✅ 已补（`c13fc86`，待验收）：`set_password`、删除、0600 文件迁移；入口在 AI 面板「模型接口」内嵌，失败回退本地 0600 文件 |
| TIER1-02 | 多模型路由完整收口 | ✅ 已补（待验收）：`route_receipt` 按任务回执、AI 面板「多模型路由…」弹窗、AI 标注「vision 出候选 → reasoning 整理草案」编排；默认关，不新增依赖 |
| B4 | 记忆印象层（四档 / GHOST / 语义去重 / episodes 召回） | ✅ 已补（本地 `15e5b09`，未推送，待验收）：`FEAT-AI-019`，10 项测试 |
| B5 | 可安装可替换的人设 / 记忆 skill | ✅ 已补（本地 `c506450`，未推送，待验收）：`FEAT-AI-020`，12 项测试；声明式 JSON，不执行代码 |

### 7.2 产品能力缺口（尚未实现）

| 能力 | 现状 |
|---|---|
| 主动性（定时提醒 / 主动搭话） | 未实现；需先定免打扰时段、最短间隔、每日上限 |
| 记忆治理 UI | ✅ 已补：桌宠空间「AI → 记忆…」/ 右键「长期记忆…」查看、编辑、删除；只动同一 0600 文件，不扩状态源 |
| 多模态截图 | 未实现；需定截图方式（框选屏幕 / 选文件）与图片压缩、费用提示 |
| 客户端搜索意图分流 | 未实现；开不开搜索由服务端决定 |
| 搜索来源展示 | 只显示正文，不展示引用与出处 |
| 停止生成按钮 | 只能靠关窗中断流式输出 |

### 7.3 行为边界

- `enable_search` 只是「允许联网」，不保证每次检索；是否强制由服务商决定。
- 搜索模式不发送 `response_format`；模型可能返回普通文本，此时按中性表情显示。
- 气泡长文本只显示前 `bubble_chars` 字，全文在聊天记录窗口。
- v0.4.0 已 push（`origin/main = 2957da3`，9 条 tag，含 `v0.4.0`）；工作树干净。

### 7.4 等条件项

| ID | 等什么 |
|---|---|
| COND-01 | 真素材人眼标定（眼眶、窄侧位移、25° 垂发/衣摆） |
| COND-02 | 真素材 IoU / F1、软 alpha 保留、socket 转化率、人工返工分钟数 |
| COND-04 | 某次 CI 变红且同 commit 干净 venv 全绿才动 ubuntu-24.04 |
| COND-05 | 182MB LFS 孤对象配额处理 |
| COND-06 | 可选依赖 `pymatting` 安装与真素材边缘标定 |

---

## 8. 目录结构（核心）

```
Desktop-Pet-Cutter-Generator/
├── desktop_pet/
│   ├── launch.py                 一站式入口（默认 GUI，--cli 命令行）
│   ├── ui_app.py                 编辑器主窗口（框选/眼眶/发缕/时间轴/AI 面板）
│   ├── cutout_to_pet.py          抠图与素材包
│   ├── pet_window.py             桌宠窗口、气泡、输入框、菜单
│   ├── anim.py                   呼吸/摇摆/眨眼/表情贴片
│   ├── arbiter.py                唯一状态源
│   ├── expr_state.py             表情状态机
│   ├── expr_alias.py             表情别名表
│   ├── ai_expression.py          AI 表情覆盖层键与降级
│   ├── effect_director.py        待机效果编排
│   ├── effect_table.json         mood 权重表（保护）
│   ├── mouth_runtime.py          嘴型三档
│   ├── mouth_overlay.py          嘴型素材
│   ├── voice_io.py               TTS / ASR
│   ├── chat_provider.py          接口请求、搜索字段、流式解析
│   ├── chat_contract.py          提示词、解析、裁剪、人设、记忆注入
│   ├── chat_worker.py            对话线程与收尾
│   ├── chat_history_store.py     聊天记录存储
│   ├── chat_history_ui.py        聊天记录窗口
│   ├── memory_store.py           长期记忆
│   ├── memory_writer.py          记忆去重 / 蒸馏 / 印象层召回
│   ├── skills.py                 人设 / 记忆 skill（声明式 JSON）
│   ├── persona_card.py           人设卡
│   ├── meeting.py                开会评审
│   ├── multi_agent_runtime.py    多 Agent 多轮讨论
│   ├── model_router.py           多模型路由
│   ├── usage_meter.py            用量统计
│   ├── secrets_store.py          密钥解析
│   ├── mcp_stdio.py              MCP stdio
│   ├── mcp_office.py             MCP 工具
│   ├── cloud_office.py           云办公事件
│   ├── cloud_inbox.py            云办公收件箱
│   ├── agent_core.py             本地 Agent 循环
│   ├── agent_bridge.py           Agent 工具桥
│   └── ui_assets/                界面图标
├── tests/                        Qt-free 为主 + GUI 冒烟
├── docs/                         状态、变更、交接、规范
└── tools/                        辅助脚本
```

---

## 9. 测试与验证

```bash
# 全量（需要 PyQt6）
python3 -m pytest -q

# Qt-free 干净 venv（按 C-1 口径带 MPLBACKEND=Agg）
/tmp/petvenv_c1/bin/python -c "import PyQt6"   # 预期 ModuleNotFoundError
MPLBACKEND=Agg /tmp/petvenv_c1/bin/python -m pytest -q -rs

# 保护文件相对基线零 diff（比对工作树，不只看 git status）
git diff --name-only v0.4.0 -- \
  desktop_pet/anim.py desktop_pet/arbiter.py desktop_pet/manifest_io.py \
  desktop_pet/manifest.schema.json desktop_pet/effect_table.json \
  desktop_pet/expr_state.py .github/workflows/tests.yml
# 输出为空才算零 diff；git status --porcelain 只能说明“有没有改过”，
# 不能证明“相对基线 v0.4.0 没改”。
```

当前回执（v0.5.2 本地批次，2026-12-05 实测；详见 [PROJECT_STATUS.md](PROJECT_STATUS.md)）：

- 离屏全量：`862 passed`（668d6de 时点快照，GUI 64；e87977c 后未复测）。
- 真干净 venv `/tmp/petvenv_c1`：`830 passed / 9 skipped / 0 failed`（668d6de 时点）；`import PyQt6` 返回 `ModuleNotFoundError`；**C-1 在该时点闭合，e87977c 后未复测**。
- 9 个 skip 节点：`test_pet_window_mouth:17`（1）、`test_v050_gui:14`（1）、`test_v032_meeting:469`（1）、`:535`（2）、`:559`（1）、`:583`（1）、`:776`（1）、`:827`（1）。
- 保护 7 项：`git diff --name-only v0.4.0 -- <7 项>` 输出为空；`arbiter.py` 单独 diff 也为空。

测试分层：

- 纯逻辑（Qt-free）：解析、裁剪、搜索字段、记忆、会议收敛、人设卡。
- 源码守卫：读 `.py` 文本断言接线，防止入口被删。
- GUI 冒烟：离屏 `QT_QPA_PLATFORM=offscreen`，覆盖输入框、气泡、嘴型等。

---

## 10. 使用入口

```bash
# 图形界面
python3 desktop_pet/launch.py

# 直接起桌宠
python3 desktop_pet/pet_window.py --sku bgy --stem bgy_001_white
python3 desktop_pet/pet_window.py --asset desktop_pet/assets/bgy/bgy_001_white.png

# 多只同屏
python3 desktop_pet/pet_window.py --sku bgy --count 3

# CLI 批量
python3 desktop_pet/launch.py --cli
```

主要交互：

- 编辑器：框选主体 → 补点 → 预览 → 眼眶 / 发缕 → 生成素材 → 启动桌宠。
- 桌宠：左键拖动 / 单击，滚轮缩放，双击暂停，右键菜单（对话、说句话、表情、动作、聊天记录、退出）。
- 桌宠空间：卡片右上角「AI」（绑接口、人设、联网搜索、聊天记录）。

---

## 11. 候选方向（均未授权 / 未排期）

> 本节是**候选池，不是路线图**。R0 已完成；候选项不跟本批走，也不因此自动获得开工授权。

| 层级 / 归类 | 项 | 前置与边界 |
|---|---|---|
| **第 0 层 · R0（已完成）** | C0–C9 十批已 push（`origin/main = ea591d4`），annotated `v0.3.3`；四条补钉已核实 | 已冻结；后续按新批次另算 |
| **第 1 层 · 零代码、可并行** | 八条创新翻成对外表述（「AI 权限最小、改完可逐比特验证」）；五档治理 / 反假绿案例库 / 用户层数据契约写成独立方法论文档；README 加「设计取舍」节 | 不动仓库、不动 `desktop_pet/`、不扩功能 |
| **第 2 层 · 补接线（R3 性质）** | 停止生成按钮、搜索来源展示、TIER1-02 路由 UI；记忆治理 UI 已补（本轮） | 不扩状态源、不加网络面 |
| **第 2 层 · 单独边界 + 显式授权** | 主动性（定时提醒 / 主动搭话）、多模态截图 | 单独授权；先定免打扰与频率、截图方式与压缩/费用 |
| **不捡** | WF-001~010 | 明确否决，禁止作为新任务捡回 |

说明：

- **记忆治理 UI** 已在本轮补接线并移出候选池：同时查看 / 编辑 / 删除 `memory_store` 的「记住…」条目与 `memory_writer` 的 episodes，仍只动 `~/.config/desktop_pet/` 下的 0600 文件，不新增状态源，也不碰 manifest / arbiter。
- **主动性 / 多模态截图** 属新网络面、新数据面，性质是「等授权」，不是 P1 排期。
- 第 2 层开工的止损线不变：真素材到位 / C-1 触发 / 真实使用者提出具体缺口 / 单独授权，满足任一才继续。
- §7.2 只描述缺口现状，本节只做归类与前置，两处不重复排优先级。

---

## 12. 授权与提交边界

- v0.4.0 已 push（`origin/main = 2957da3`，9 条 tag）；工作树干净，无未提交改动。
- 保护 7 项零 diff；如需改动，必须单独授权。
- 默认零网络；新增联网能力必须默认关，并保留显式开关与失败提示。
- 不新增 Python 依赖、不下载模型权重。
