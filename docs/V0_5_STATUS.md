# v0.5.0 项目状态

> 生成日期：2026-12-01
> 口径：以 main 分支最新 docs 提交（`git log -1`）为准，不以 `v0.5.0` tag 为准。
> 版本号：`v0.5.0`（不是 v5.0）。
> 版本轴：`v0.5.0` tag **现值指向 `c583837`**（tag 对象 `a552c372…`；原指向 `a838e88`，是其祖先），**不含本文件**；本文件订正于其后的 docs 提交（前一批 `fa62633`，本批见 `git log -1`）。按 tag clone 拿到的是订正前快照。v0.5.0 功能基线为 `a838e88`（历史）；v0.5.1 的 A（`.raw` 真读）与 B3（fact 守卫）代码增量记在 §11。仓库另有 `v0.6.0` / `v0.6.1` 两个 release 标签，见 §2.1。

## 1. 一句话

v0.5.0 只新增三块能力：**人设拆两层（性格形式层 + 故事层）**、**记忆写回管道**、**双向 0–5 心关系矩阵**；其余全部挂在 v0.4.0 的 `multi_agent_runtime` / `chat_provider` / `playback_gate` / `persona_card` / `memory_store` 上。`arbiter.py` 与 6 项代码零 diff；`.github/workflows` 由 CI 提交新增（见 §4.6）。

## 2. 版本与提交

| 项 | 值 |
|---|---|
| 功能提交 | `5a79e7c` feat(v0.5.0): 增加性格形式层、记忆写回管道与双向关系矩阵 |
| 文档回执 | `a838e88` docs(v0.5.0): 回填交接、变更与项目状态 |
| annotated 标签 | `v0.5.0` |
| annotated 标签对象 | `a552c372…`（现行对象；首版记录的 `370c45d…` 已被后续重打取代） |
| 标签指向 commit | `c583837`（`feat(memory): 自动记忆默认开启`；原指向 `a838e88`，为其祖先） |
| 本地 tag 总数 | 12 |
| 远端 tag 总数 | 12（实测 `git ls-remote --tags origin`） |
| 归属 | 12 = 旧 8 条 + `v0.4.0` + `v0.5.0` + `v0.6.0` + `v0.6.1`；均已推送 |

> 订正（2026-12-04，只读核对）：`v0.5.0` 已从 `a838e88` 前移到 `c583837`（tag 对象 `a552c372…`），本地与远端一致；本地 / 远端 tag 各 12 条。首版「10 条 / 对象 `370c45d…` / 指向 `a838e88`」为当时快照，已作废。

### 2.1 v0.6.x tag 用途与版本轴口径

- `v0.6.0` → `294d2a2`（`ci: 推 v* 标签自动构建 Windows 包并发布 Release`）：**release / 打包标签，不是本记忆批次的功能版本**。
- `v0.6.1` → `123c5c0`（分享导入 / 记忆展示 / 人设拆层等功能提交）：同样是 release 流程所打标签，早于 B2 / B3。
- **版本轴决定**：`V0_5_1_BOUNDARY.md` / §14 这套「v0.5.1」是**未打 tag 的工作轴**，继续沿用，不因仓库存在 `v0.6.x` 而改锚；若后续要以 `v0.6.x` 为功能版本轴，需另起授权并统一提交序列、回执与 CHANGELOG，禁止两套话并行。
- 「真源不在 `v0.5.0` tag」结论仍成立，锚点由 `a838e88` 换为 `c583837`（仍早于 `4f43420`）。

## 3. 三个新开关（彼此独立；自动记忆默认开）

```json
"persona_v5":        { "enabled": false },
"memory_autowrite":  { "enabled": true, "distill_every": 5 },
"relation":          { "enabled": false }
```

`persona_v5` / `relation` 仍默认关；`memory_autowrite` 自 `c583837` 起默认开（缺省块补为 true，显式 `enabled: false` 仍尊重）。

| 开关 | 打开后 | 关闭后 |
|---|---|---|
| `persona_v5.enabled` | 人设卡追加 2–3 层「触发 / 表达 / 收回」；故事层按双门槛注入 | 不读 `layers`、不读 `lore` |
| `memory_autowrite.enabled` | 每轮追加 `.raw`，每 `distill_every`（默认 5）轮蒸馏 | 零写盘、零调用 |
| `relation.enabled` | 双向心数、口吻、冲突 / 回升 / 解锁生效 | 不读 `relations` |

三开关全关时：零写盘、零请求、不读 `lore` / `relations`，prompt 与 v0.4.0 **逐字一致**。三者不与 `chat.enabled` / `entertainment.enabled` / `chat.search` 合并。蒸馏复用已启用的 `chat_provider`，不新增 host / key / 网络面。

## 4. 测试与验收

### 4.1 三组数字的关系

| 环境 | 结果 | 说明 |
|---|---|---|
| 离屏全量（有 PyQt6，HEAD） | `822 passed` | **v0.5.1 历史锚点，沿用未复测**；本机 `QT_QPA_PLATFORM=offscreen python3 -m pytest -q`；**离屏口径，真 venv 未复测**，不作 C-1 验收 |
| 干净 venv（无 PyQt6，HEAD） | `775 passed / 7 skipped / 2 failed`（合计 784） | **v0.5.1 历史锚点**；`/tmp/petvenv2` 已不存在；该行**沿用旧测值、未复测**，7 skipped = 6 条目 / 7 节点同样沿用，不作 C-1 验收 |
| 差值 | 上轮配对 `807 − 784 = 23` | **v0.5.1 历史锚点配对**；两个模块级 skip 文件把 25 个用例（19 + 6）折成 2 个 skip 节点，净少 23 个节点；本批**不计算** `822 − 784`（venv 分母未复测） |

- `test_pet_window_mouth.py` 19 个用例被模块级 `importorskip` 折成 1 个 skip 节点；
- `test_v050_gui.py` 6 个用例被模块级 `importorskip` 折成 1 个 skip 节点；
- 25 个用例 − 2 个 skip 节点 = 23，与 `807 − 784` 对齐。
- v0.5.0 tag 回执仍为 `796 passed`（当时 `test_v050_gui.py` 只有 2 个用例）；
  HEAD 依次追加：`c9b4e1a` +5（GUI +4、episodes 列表 +1）、P1/P2/P3 各 2 共 +6、
  `c583837` 记忆默认开净 +1（+2 加、−1 删）、A 批事件原文 +1 → 809。
  `807 − 796 = 11 = 5 + 6`，无未归属项。
  v0.5.1 历史锚点：`807 → 822 = 15`，逐 commit 拆全（按 `def test_` 增减计）：
  `c583837` 净 +1（+2/−1）、`952ab63` +1、`2b61a68` 净 0（+2/−2）、`297380c` +4、
  `d3c8965` +4、`123c5c0` +3、`e1ab86b` +2；`1+1+0+4+4+3+2 = 15`，无未归属项。
  其中 `952ab63` **在 `c0eb7a1` 之后**，故 807 不含 A 的测试，A 的 +1 计入这 15。

### 4.2 七个 skip 是谁

`pytest -rs` 共 6 个 skip 条目、合计 7 个节点；`test_v032_meeting.py:535` 一个条目含 2 个节点，所以「条目数」与「节点数」差 1。

| 位置 | 数量 | 原因 |
|---|---|---|
| `tests/test_pet_window_mouth.py:17` | 1（模块级，覆盖该文件 19 用例） | 干净 venv 无 PyQt6，按 D 档整文件 skip |
| `tests/test_v050_gui.py:14` | 1（模块级，覆盖该文件 6 用例） | `importorskip("PyQt6")` |
| `tests/test_v032_meeting.py:469` | 1 | `importorskip("PyQt6.QtCore")` |
| `tests/test_v032_meeting.py:535` | 2 | 同上 |
| `tests/test_v032_meeting.py:559` | 1 | 同上 |
| `tests/test_v032_meeting.py:583` | 1 | 同上 |
| **合计** | **7** | 2 个模块级节点 + 5 个普通 skip 节点 |

与 v0.3.3「skip 恒 1」的差异来源：本版新增 `test_v050_gui.py`（1 个模块级 skip），且 `test_v032_meeting` 的 4 处 `importorskip`（`:535` 含 2 个节点，共 5 个节点）一直存在，只是此前未逐条登记。

### 4.3 两项 failed 的处置（P0-1 选 A：留痕）

| 用例 | 位置 | 原因 |
|---|---|---|
| `test_expert_worker_search_only_feeds_host_summary` | `tests/test_v032_meeting.py:776` | 用例内直接 `from PyQt6.QtCore import QCoreApplication`，未走 `importorskip` |
| `test_expert_worker_search_skipped_when_not_ready` | `tests/test_v032_meeting.py:826` | 同上 |

- 两项均为既有用例，非 v0.5.0 引入；触发条件是干净 venv 无 PyQt6。
- 本批按 **A 方案**处置：不改代码、不补守卫、不重跑、不重打已推送的 annotated tag。
- 代价如实登记：**五项 Go ③ 本期未通过；C-1「真干净 venv 全绿」口径本期未闭合**，不能包装成全绿。

### 4.4 「Qt-free 环境」的定性

- 上表第二行是**真干净 venv 实测**（历史证据，本轮未复测）：`/tmp/petvenv2`（Python 3.10.12），只装 CI 五包 `numpy / opencv-python-headless / pillow / matplotlib / pytest`，无 PyQt6；该 venv 已不存在。两条证据：`import PyQt6` → `ModuleNotFoundError`，`MPLBACKEND=Agg pytest -q` → `768 passed / 7 skipped / 2 failed`。
- 因此 **C-1 未闭合的原因不是证据形态，而是实有 2 项 failed**（`test_v032_meeting.py:776/826`）。结论不变，依据已换。
- 另有一种更弱的 `PYTHONPATH` 注入空 `PyQt6` 包的模拟：`768 passed / 5 skipped / 2 failed / 2 collection errors`。它只用于解释 skip 记账差异，**不作为验收证据**；不得用它替代上面的真 venv 回执。

### 4.5 干净 venv 回执

```bash
$ /tmp/petvenv2/bin/python -c "import PyQt6"
ModuleNotFoundError: No module named 'PyQt6'

$ cd /home/wxx/my_project/Desktop-Pet-Cutter-Generator
$ MPLBACKEND=Agg /tmp/petvenv2/bin/python -m pytest -q
2 failed, 768 passed, 7 skipped in 2.11s
```

五包安装命令：

```bash
python3 -m venv /tmp/petvenv2
/tmp/petvenv2/bin/python -m pip install numpy opencv-python-headless pillow matplotlib pytest
```

### 4.6 保护 7 项：6 项代码零 diff + 1 项 CI 新增留痕

基线自 `ea591d4` 前移至 `v0.4.0`（v0.4.0 之后的提交才纳入本版比较范围）。

**7 项清单（逐项点名）**

1. `desktop_pet/anim.py` — 零 diff
2. `desktop_pet/arbiter.py` — 零 diff（属 7 项之一，不是第 8 项）
3. `desktop_pet/manifest_io.py` — 零 diff
4. `desktop_pet/manifest.schema.json` — 零 diff
5. `desktop_pet/effect_table.json` — 零 diff
6. `desktop_pet/expr_state.py` — 零 diff
7. `.github/workflows` — **非零 diff**：`bd79869` 新增 `build-exe.yml`（48 行）、`294d2a2` 新增 `release-exe.yml`（90 行）、`9f48d94` 修改发布配置；均为 CI / 打包提交，非记忆批代码

```bash
git diff --name-only v0.4.0 -- desktop_pet/anim.py desktop_pet/arbiter.py \
  desktop_pet/manifest_io.py desktop_pet/manifest.schema.json \
  desktop_pet/effect_table.json desktop_pet/expr_state.py .github/workflows
# 6 个代码文件输出空；.github/workflows 输出 build-exe.yml / release-exe.yml

git diff --name-only v0.4.0..HEAD -- desktop_pet/anim.py desktop_pet/arbiter.py \
  desktop_pet/manifest_io.py desktop_pet/manifest.schema.json \
  desktop_pet/effect_table.json desktop_pet/expr_state.py .github/workflows
# 同上
```

回执：6 个代码文件两条命令均无输出；`.github/workflows` 非空。**从 `v0.4.0` 起「保护 7 项零 diff」整条就不成立**，v0.5.0 那批回执同样写错，不只是本批；准确口径改为「6+1 零 diff + 1 项 CI 新增留痕」。

**停线判定（登记）**：边界文档把「保护 7 项」列为停线条款，本轮因 `.github/workflows` 非空触发。经本轮执行者按 `git log / git diff` 核对：改动来自 `bd79869` / `294d2a2` / `9f48d94` 的 CI 打包功能，未触碰 6 个受保护代码文件（含 `arbiter.py`），且早于本次记忆批次。**判定：停线解除，保留 CI 新增留痕**；判定人：本轮执行者（用户授权核对），日期 2026-12-04。若后续要求 workflows 也纳入冻结，需另起授权并把基线重设为 `9f48d94`。

**仓库状态**：`git status` 仅剩 `M desktop_pet/launch.py`、`M desktop_pet/ui_app.py`（用户既有未提交改动，非本批）；两份 docs 已随本次独立 docs commit 入库（本地领先 `origin/main` 由 2 变 3，未 push、未动 tag）。后续 push 勿用 `git add -a` / `git commit -a`。

## 5. 新增模块与字段校验口径

| 模块 | 职责 |
|---|---|
| `desktop_pet/persona_lore.py` | 故事条目白名单、双门槛（心数 + 熟悉度）+ 当前输入触发词、最多 3 条、只注入 `fact` / `sayable` |
| `desktop_pet/relation_store.py` | 双向心数矩阵、`0..5` clamp、冲突 / 回升 / 衰减 / 解锁、`source: code`、只读 `_stance` |
| `desktop_pet/memory_writer.py` | `.raw` 每轮追加、每 N 轮蒸馏、`pending` 补写、0.92 去重、`supersede` 留旧版、三类隔离、召回打分 |
| `desktop_pet/persona_context.py` | 给单聊与娱乐讨论共用 `[relation]` / `[tone]` / `[lore]` 段 |
| `desktop_pet/persona_editor_ui.py` | 人设编辑两个 tab：性格形式层 / 故事层（含门槛与 `sayable` 预览） |

**字段校验的实际行为（本版 = 整卡作废）**：

- `persona_card.py:225`：`set(raw) - FIELD_KEYS` 非空 → `normalize_persona` 返回 `None`；`load_persona` 随之返回 `None`，运行时回默认口吻。即「未知字段 → 整卡作废」。
- `persona_card.py:191`：`layers` 的击穿条件命中 `BREAK_BANNED`（`persona_card.py:52`）→ 抛 `ValueError` → 同样整卡作废。
- 这与 `chat_contract.clamp()`（`chat_contract.py:241`）不同：`clamp` 是**字段级回落**（越界 `emotion → normal`、`action → none`），不丢整条回复。
- 差异属设计边界，不回滚、只留痕：人设卡是用户手写配置，坏卡整张回默认口吻比「悄悄丢一个字段继续跑」更容易发现。
- 词表只是**兜底**，不是主闸：主闸是 `layers` 三格只收形态触发的结构校验 + 故事层双门槛；字符串启发式防不住「来处」「那叠纸」「以前待过的地方」，不要把它当唯一防线。

## 6. 功能清单与规则

| 能力 | 行为 |
|---|---|
| 人设两层 | `<sku>__<stem>.json` 形象级；`layers` 2–3 层，每层恰好 `trigger` / `expression` / `break_condition`；击穿条件含身世、童年、遭遇等事件词整卡作废（兜底，非主闸） |
| 故事层 | 当前输入出现 `trigger` 且 `min_hearts` / `min_familiarity` 同时满足才注入；最多 3 条；只给 `fact` + `sayable`；`unsayable` 永不进 prompt；`inferred` 不注入；`LORE_GUARD` 固定声明 `fact` 只作知识、不是身世 |
| 记忆管道 | `.raw` 0 调用追加 → 每 N 轮蒸馏 → 失败入 `pending` 下轮补写 → 0.92 去重 → 同 `key` 新事实 `supersede` 旧条并保留旧版本 → owner / pet / meeting 三类物理隔离；`inferred` 标 `unverified` 且不召回 |
| 去重实现 | 0.92 相似度是**字符二元组字面去重**，不是语义余弦；与蓝图借用的语义去重不同，登记为**实现降级** |
| 关系矩阵 | 每对双侧 0–5 心、`source: code`；新形象对 owner 与所有已有形象双侧各 2 |
| 互揭短 | 双向严格 0 才触发；只用已解锁 `sayable`，不碰 `unsayable`、不编新身世、不扩散到 owner；单向 0 不触发 |
| prompt 顺序 | `[persona] → [relation] → [tone] → [lore] → 当前输入`；空段时与 v0.4.0 逐字一致 |
| UI | 记忆治理窗口汇总「记住…」条目与 episodes（对话 / 群聊 / 对某只），可新增 / 编辑 / 删除 / 清空；顶部三开关 + 蒸馏间隔写回 `agent.json`；关系页可初始化「对主人 2 心」并按目标手动校正；娱乐席位右键「对 TA 的态度（只读）」「调解 +1 心」；人设编辑新增两个 tab |
| 导出 | 历史 Markdown 导出新增「关系附录」；不导出 episodes 原文 |

`[tone]` 的生成归属：由代码按 `hearts` 查**封闭六档表**（`relation_store.py:226`）得出，纯值驱动、不由模型生成、不含心数自评；与 `[relation]` 同属 `source: code`，模型只读。六档是封闭枚举，模型无法用「请演得像 2 心」之类的话术绕过或改写心数。

### 6.1 关系事件规则

| 事件 | 触发 | 变化 | 边界 |
|---|---|---|---|
| 冲突 | 只读 `multi_agent_runtime._stance` + 可观察措辞 | 该对 −1 | 单场每对最多 −1；按档 −1，不连掉、不跨档跳过；同场冷却；下限 0 |
| 正常沟通 | 无冲突的一轮 | `familiarity +1`；达阈值只解锁对方 `known_lore` | 解锁只加「知道」，不自动进 prompt |
| 回升 | 连续 3 轮无冲突 | +1 | 上限 5；同场冷却 |
| 调解 | 席位菜单「调解 +1 心」 | 被调解方 +1 | 上限 5；只改一侧；写 `source: user_explicit` |
| 时间衰减 | 已移除（v0.5.1） | 0 | 无时间衰减；规则口径跨 ≥7 天不变，测试取 30 天更严；0 只能由冲突打出 |

## 7. 数据落点（全部 0600，不进仓库）

```
~/.config/desktop_pet/persona/<sku>__<stem>.json     人设卡（缺省回落 <sku>.json）
~/.config/desktop_pet/lore/<sku>__<stem>.json        故事条目
~/.config/desktop_pet/relations/<sku>__<stem>.json   双向心数 / 熟悉度 / known_lore / cooldown
~/.config/desktop_pet/memory/<sku>__<stem>__owner.json
~/.config/desktop_pet/memory/<sku>__<stem>__pet__<other>.json
~/.config/desktop_pet/memory/<sku>__<stem>__meeting.json
~/.config/desktop_pet/memory/.raw/YYYY-MM-DD.jsonl
~/.config/desktop_pet/memory/.pending/pending.jsonl
```

`<sku>__<stem>` 形象级隔离：A 的 episodes 不进 B 的请求。旧 `<sku>.json` 只作人设 / 音档兜底，关系与记忆不回退。

## 8. 离屏演示结果

| 演示项 | 结果 |
|---|---|
| 三开关全关 | prompt 逐字一致 `True`；不出现 `[relation]` / `[lore]`；`on_turn` 连续三轮各返回 `0`（0 = 本轮落盘条数；关闭时不读、不写、不调用），记忆目录 0 文件 |
| 人设两层 | `[persona]` 追加两条「层次」；v5 关时不出现「层次」 |
| 关系 + 口吻 + 故事 | `[relation] hearts: 3 target: owner` → `[tone]` 为代码查表输出 → `[lore]` 命中「下雨」；门槛为 `hearts=3 ≥ min_hearts=2` 且 `familiarity=2 ≥ min_familiarity=1`，两数同时满足 |
| 故事边界 | `unsayable` 未泄漏；未命中时整段为空串 |
| 冲突 | 2 → 首次 1 → 同场再来仍 1（冷却）→ 新场 0 |
| 双向 0 揭短 | 仅双向 0 触发，只引用已解锁 `sayable`；单向 0（一侧 0、一侧非 0）**不触发** |
| 记忆 | 5 轮 `.raw` 蒸馏出 1 条 episode，仅落 `demo__idle__owner.json`；其它形象目录不存在；召回可用 |

## 9. 断言覆盖清单

| # | 断言 | 状态 |
|---|---|---|
| 1 | 三开关全关时 prompt 与 v0.4.0 逐字一致 | 已覆盖 |
| 2 | `unsayable` 永不进 prompt / 不泄漏 | 已覆盖 |
| 3 | `fact` 只作知识，不被复述成第一人称身世 | 已覆盖：`LORE_GUARD` 与记忆块守卫固定写「不是你的身世、不改第一人称」，`test_lore_fact_guard_keeps_knowledge_not_backstory` / `test_recall_fact_not_first_person_in_prompt` 断言 |
| 4 | 双向严格 0 才触发互揭短 | 已覆盖（`both_zero` + 互揭短测试） |
| 5 | 单向 0 不触发互揭短 | 演示核对：一侧 0、一侧 2 时 `both_zero=False`，互揭短段为空 |
| 6 | `inferred` 条目不参与召回 / 人格 / 关系 | 已覆盖 |

## 10. 已知限制 / 未验证

- **C-1 清洁口径未闭合**：干净 venv 有 2 项既有 `test_v032_meeting` 失败（见 4.3），本批按 A 方案留痕，不改代码、不重打 tag。
- 真实声卡播放、嘴型同步、Win/mac、真实 TTS、12 席长稳沿用 v0.4.0 未验证项。
- 无时间衰减（v0.5.1 起）；不做完整遗忘曲线，也不做 `A-MEM` 式记忆演化。
- `inferred` 条目只落盘展示，不自动转正；无「改判来源」入口。
- 续跑从磁盘读关系只读值，不重写 `hearts`；历史导出只带关系快照。
- 故事注入只扫当前输入，不做跨轮递归扫描。

## 11. 下一版候选（v0.5.1 进行中）

A（`exact` 档真读 `.raw` 主干 detail）与 B3（`fact` 守卫 + 两条自动断言）已落地；以下仍为候选。

- 关系页增加按席位的双向矩阵筛选与时间线。
- **episodes 语义召回**接入娱乐讨论（当前只接单聊）。
- 衰减调度（启动时 / 每日一次）与用户可见的「变冷」提示。
- 真实设备上的语音链路联调，不再只靠 fake player。

> 「沟通越多越了解对方故事」本期已交付：由 relation 层 `familiarity → known_lore` 解锁实现，不属于缺口。上面第 2 条仅指 **episodes 语义召回**接入娱乐讨论，属增强项。

## 12. 相关文档

四份文档的功能事实基线为 `a838e88`（v0.5.0 时点）；当前真源以本文件与 `git log -1` 为准，本批 docs 订正了其中与实测不一致的 tag / 测试 / 基线口径。

- [HANDOFF_V0_5.md](HANDOFF_V0_5.md)：交接、数据落点、行为口径
- [CHANGELOG.md](CHANGELOG.md)：v0.5.0 变更条目
- [PROJECT_STATUS.md](PROJECT_STATUS.md)：全量功能 ID 与状态计数
- [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md)：能力地图与配置速查
