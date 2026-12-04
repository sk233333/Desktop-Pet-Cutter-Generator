# v0.5.0 交接文档（2026-12-01）

> 本文件随 **v0.5.0** 一起提交。精确提交点以 `git describe --tags --always`
> 与 `git log -1` 为准；功能提交为 `5a79e7c`，标签打在其后的文档回执提交上。
> 版本轴：`v0.5.0` tag **现值指向 `c583837`**（tag 对象 `a552c372…`；原指向
> `a838e88`，是其祖先），不含其后的 docs 订正；状态真源以 main 最新 docs 提交
> 为准（前一批 `fa62633`，本批见 `git log -1`），不以 tag 为准。
> 订正（2026-12-04）：本地 / 远端 tag 各 12 条，另含 `v0.6.0 → 294d2a2`、
> `v0.6.1 → 123c5c0`（release 标签，非本记忆批次功能版本）。

## 1. 一句话

v0.5.0 只新写三块：**人设拆两层（性格形式层 + 故事层）**、**记忆写回管道**、
**双向 0–5 心关系矩阵**；其余全部挂在 v0.4.0 的 `multi_agent_runtime` /
`chat_provider` / `playback_gate` / `persona_card` / `memory_store` 上。
`arbiter.py` 与保护 7 项零 diff。

## 2. 三个新开关（默认关、彼此独立）

```json
"persona_v5":        { "enabled": false },
"memory_autowrite":  { "enabled": false, "distill_every": 5 },
"relation":          { "enabled": false }
```

- 三者不与 `chat.enabled` / `entertainment.enabled` / `chat.search` 合并。
- 三开关全关：零写盘、零请求、不读 `relations` / `lore`，prompt 与 v0.4.0
  逐字一致（测试 `test_prompt_is_bit_identical_when_new_blocks_empty`）。
- 蒸馏复用已启用的 `chat_provider`，不新增 host / key / 网络面；关闭时零调用。

## 3. 新增模块

| 模块 | 职责 |
|---|---|
| `persona_lore.py` | 故事条目白名单、双门槛（心数 + 熟悉度）+ 当前输入触发词、最多 3 条、只注入 `fact` / `sayable` |
| `relation_store.py` | 双向心数矩阵、`0..5` clamp、冲突 / 回升 / 衰减 / 解锁、`source: code`、只读 `_stance` |
| `memory_writer.py` | `.raw` 每轮追加、每 N 轮蒸馏、`pending` 补写、0.92 去重、`supersede` 留旧版、三类隔离、召回打分 |
| `persona_context.py` | 给单聊与娱乐讨论共用 `[relation]` / `[tone]` / `[lore]` 段 |
| `persona_editor_ui.py` | 人设编辑两个 tab：性格形式层 / 故事层（含门槛与 `sayable` 预览） |

## 4. 数据落点（全部 0600，不进仓库）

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

`<sku>__<stem>` 形象级隔离：A 的 episodes 不进 B 的请求。旧 `<sku>.json`
只作人设 / 音档兜底；关系与记忆不参与旧卡回退。

## 5. 行为口径

- 关系事件全部代码判：冲突只读 `multi_agent_runtime._stance` 与可观察措辞，
  **不调用 LLM 打分**；单场每对最多 −1、带冷却、不越级、不低于 0。
- 正常沟通 `familiarity +1`，达阈值只解锁对方 `known_lore`，不自动进 prompt。
- 连续 3 轮无冲突回升 +1，同场冷却；衰减下限 1，0 只能由冲突打出。
- 双向严格 0 才触发「互揭短」；单边 0 只冷脸。揭短只用已解锁 `sayable`，
  不碰 `unsayable`、不编新身世、不扩散到 owner，`until_rounds` 照旧硬停。
- 心数只调语气 / 句长 / 称呼 / 是否接话；0 心答 `2+3` 仍是 `5`，只是更短。
- 记忆：`source ∈ {user_explicit, observed, inferred}`；`inferred` 标
  `unverified`，不参与召回 / 人格 / 关系；写入前 0.92 去重；同 `key` 新事实
  只把旧条 `active` 置 false 并保留原文。

## 6. 测试与验收

```
QT_QPA_PLATFORM=offscreen python3 -m pytest -q
# 796 passed（GUI 60：test_pet_window_mouth + test_v032_meeting + test_v050_gui）
# MPLBACKEND=Agg 下新增 18 项 Qt-free 测试全过
```

- 新增 18 项纯逻辑测试 + 2 项 GUI 测试；fake provider 完成蒸馏 / pending 补写，
  不连真实 API / TTS / 网络。
- 干净 venv `/tmp/petvenv2`（Python 3.10.12，只装 CI 五包，无 PyQt6；
  `import PyQt6` → `ModuleNotFoundError`）在 `MPLBACKEND=Agg` 下：
  **768 passed / 7 skipped / 2 failed**（6 个 skip 条目、7 个节点；`:535` 一条含
  2 个节点）。7 skipped 中 2 个是模块级（`test_pet_window_mouth.py:17`、
  `test_v050_gui.py:14`），5 个来自 `test_v032_meeting` 的 4 处 `importorskip`
  （`:469` 1、`:535` 2、`:559` 1、`:583` 1）。2 failed 是既有
  `test_v032_meeting.py:776/826` 在用例内直接 `from PyQt6.QtCore import
  QCoreApplication`，非本版引入；按 P0-1 选 A 留痕，**C-1 真干净 venv
  全绿口径本期未闭合**。
- 另一种 `PYTHONPATH` 注入空 `PyQt6` 包的模拟为 768 passed / 5 skipped /
  2 failed / 2 collection errors；skip 记账不同，不作为验收证据。
- 保护 7 项零 diff（基线自 `ea591d4` 前移至 `v0.4.0`，工作树与
  `v0.4.0..HEAD` 两条 `git diff --name-only` 均为空），`arbiter.py` 零 diff。

## 7. 已知限制 / 未验证

- 真实声卡播放、嘴型同步、Win/mac、真实 TTS、12 席长稳沿用 v0.4.0 未验证项。
- 关系衰减只做下限保护，不做完整遗忘曲线；`A-MEM` 式记忆演化不做。
- `inferred` 条目只落盘展示，不自动转正；用户未提供「改判来源」入口。
- 续跑从磁盘读关系只读值，不重写 `hearts`；历史导出只带关系快照，不带 episodes 原文。
- 故事注入只扫当前输入，不做跨轮递归扫描。

## 8. 下一版候选（v0.5.1）

- 关系页增加按席位的双向矩阵筛选与时间线。
- 记忆召回接入娱乐讨论（当前只接单聊）。
- 衰减调度（启动时 / 每日一次）与用户可见的「变冷」提示。
- 真实设备上的语音链路联调，不再只靠 fake player。
