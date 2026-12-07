# v0.5.1 边界文档：记忆蒸馏与关系层优化

> **来源**：`~/Downloads/记忆蒸馏与关系层优化交接_V0_5_1(1).md`（定稿版）。
> **授权**：用户已给「按 v0.5.1 定稿执行」的显式指令；本文是阶段 1 的零代码产物。
> **版本轴**：`v0.5.1`（工作轴，未打 tag，继续沿用）。状态真源以 `main` HEAD 为准，不以 `v0.5.0` tag 为准；`v0.5.0` 现值指向 `c583837`（tag 对象 `a552c372…`），`a838e88` 是其祖先。仓库另有 `v0.6.0 → 294d2a2`、`v0.6.1 → 123c5c0` 两个 release 标签，不改变本工作轴。

## 0. 三处定稿（不再回问）

| # | 事项 | 定稿 | 代码落点 |
|---|---|---|---|
| 1 | detail 去向 | **B：留 GHOST 指针**；从 prompt 与 memory 主档删 detail，`.raw` 指针保留，允许按 cue 升档；**A 硬删分支作废** | `memory_writer` 冷层条目保留 `raw` 指针，不写 detail |
| 2 | 时间衰减 | **作废并显式写入边界文档**；好感度在没遇到对方时不变 | 删除 `relation_store.apply_decay`，见 §2 |
| 3 | 增幅方向 | **只改受影响方单向**；冲突不得自动推成对称扣分 | `apply_relation_delta` 默认只写一方 |

## 1. 与现码对齐（按实现写，不按交接文档示意路径）

```
~/.config/desktop_pet/
├── relations/<sku>__<stem>.json          # 现码目录是复数；每形象一份，target 在心数 map 内
├── memory/<scope>__owner.json            # 对主人
├── memory/<scope>__meeting.json          # 群聊
├── memory/<scope>__pet__<other>.json     # 对另一只
├── memory/.raw/YYYY-MM-DD.jsonl          # 原文取证，0600，永不进请求
└── memory/.pending/pending.jsonl         # 蒸馏失败暂存
```

- `scope = <sku>` 或 `<sku>__<stem>`；沿用形象级分键，旧 `<sku>.json` 只作人设 / 音档兜底，记忆与关系不回退。
- 关系文件现字段：`sku / stem / hearts / familiarity / known_lore / cooldown / sources / updated_at / source`。
  v0.5.1 新增 `affinity`（target → 0..99）与 `last_event_at`；**旧文件缺 `affinity` 时按 50 补齐**，不重写其它字段。
- 单写者：`hearts / affinity / [tone] / [recall]` 全部 `source: code`，模型不可写、不可自评。

## 2. 偏离留痕：本批唯一改动既有行为的点

**事实**：`relation_store.apply_decay`（7 天、下限 1）在运行时**零调用点**——全仓仅
`relation_store.py` 定义 + `tests/test_v050_persona_memory_relation.py` 两处调用；
启动钩子、定时入口、UI 展示均未使用。

**处置**：

1. 删除 `apply_decay` 函数；运行时调用点 N = 0，无需清理其它入口。
2. `test_revive_and_decay_floor` **不删节点**，重命名为 `test_no_time_decay_and_revive`：
   保留 revive 断言，把 decay 部分换成正面断言「跨 7 天 relation 文件内容与 mtime 均不变」。
   1 换 1，测试总数不变。
3. **保留** `cooldown`（防刷）与「连续 N 轮无冲突 / 主人调解 +1 / 支持 +50」等**事件驱动回升**；
   删的只是按墙钟时间的衰减。
4. 「默认关下行为等价 v0.5.0」**撤回**，精确口径改为：
   **请求链 / prompt 行为等价，relation 持久化按本版新规**——三开关全关仍
   `prompt 逐字一致 True`，但旧版跑 7 天会掉好感、新版不掉。
5. §1 基线数字（v0.5.0 的 796 / 768+7+2 / 净差 19）是**改动前快照**，实施后按实测回填。

## 3. 关系层规格（P1）

- 初始：新 pair 一律 `2 心 / affinity=50`，双侧各写一份；含新桌宠、对主人、对已有桌宠。
- 进度条：`affinity ∈ [0,100)`；`≥100 → hearts+1, affinity−100`；`<0 → hearts−1, affinity+100`；
  5 心 / 0 心触底不溢出。
- 单次事件 ±50 封顶；每对每场每类信号最多 1 次、带冷却。
- 双向非对称：`A→B` 与 `B→A` 独立；默认只改受影响方。
- **无时间衰减**：relation 仅在命中 target 的事件轮写入；冷却不是衰减。
- 0 心只能由冲突打出；双向均为 0 才进互揭短态，且只翻已解锁 `sayable`。

验算：`2/85 − 50 = 2/35`（不降心）；`2/50 + 50 = 3/0`（升心）。

## 4. 四动作契约（P2）

| 动作 | 触发 | LLM 调用 | 写哪 |
|---|---|---|---|
| `append_turn` | 每轮末 | 0 | `memory/.hot/<meeting_id>.jsonl`；命中非 neutral `act` 时同步一条 `.raw` 事件（`id` 与 `.hot.raw` 同为 `#t`，detail ≤80） |
| `apply_relation_delta` | `_stance` 命中信号 | 0 | `relations/<sku>__<stem>.json` |
| `distill` | 累计 N 轮（非墙钟） | 1 | `memory/` 冷层，按 sku 分键多份 gist |
| `recall` | 拼 prompt 前 | 0 | 仅返回一行 `[recall]` + 一句 gist |

槽位形状：`{"t", "meeting", "speaker", "target", "act", "stance", "topic", "raw"}`；
`act ∈ {conflict, jeer, support, interrupt, neutral}`。冷层**只在蒸馏点写一次**，不每轮重写、不硬删 `.raw`。

## 5. tier 与 `[recall]`（P3）

- `exact`（刚散会）：一行 `[recall]` + gist + 最多 3 条主干 detail；按当前输入匹配 topic/act，每条 detail ≤80 字，不拼整场原文。
- `fuzzy`（累积 N 轮后）：只留 gist + 一行 `[recall]`；无相似命中时同样只回标签 + gist，不硬凑 detail。
- 细节去向按 B：detail 从 prompt 与主档移出，`.raw` 文件保留、蒸馏不删；回查键 `(meeting, #t)`，不建映射表。
- 骨架免疫模糊：`user_explicit` / 决策 / 承诺 / `fact` / 关系格子永不进模糊层；`inferred` 不参与人格。
- `familiarity` 照常涨、`known_lore` 照常解锁，detail 强度独立下降。
- `[recall]` 与 `[tone]` 同归 `source: code`，代码查封闭表；全文无「请演得像记不清」。

## 6. 红线（沿用 v0.5.0）

- 三开关独立、全关 `prompt 逐字一致 True`；不新增第四个开关。
- 保护 7 项自 `v0.4.0` 的准确口径是 **6 项代码零 diff + 1 项 CI 新增留痕**：
  `anim.py` / `arbiter.py` / `manifest_io.py` / `manifest.schema.json` / `effect_table.json` / `expr_state.py` 零 diff；
  `.github/workflows` 由 CI 提交 `bd79869` / `294d2a2` / `9f48d94` 新增，非本批代码改动（停线判定见 §8）。
- 热层 / `.raw` 不进仓库、0600；不新增网络面，蒸馏复用已启用 `chat_provider`。
- 0 心答 `2+3` 仍是 `5`；四场景 × 三口吻第 1 轮仍收敛。

## 7. 验收与提交形态

- 批次：docs 独立 commit；P1 / P2 / P3 各自 `feat + test` 同 commit；不 push，不新 tag。
- 每批：`QT_QPA_PLATFORM=offscreen python3 -m pytest -q` 全量；最后真干净 venv
  `/tmp/petvenv2` 复测并点名 `test_no_time_decay_and_revive`（**本轮未执行：该 venv 已不存在**，旧值沿用）。
- 回执按交接文档 §14 模板填；`apply_decay` 移除单列一行，不混进「新增功能」。

## 8. §14 回执（本轮实测）

| 项 | 结果 |
|---|---|
| 提交序列 | **origin/main = `4f43420`**；本地领先 3 个：`e1ab86b` B3(feat+test) → `78e8747` docs → 本次 docs commit（`git log -1`；均未 push、未动 tag）。`952ab63`（A，`.raw` 真读）位于 `c0eb7a1` 之后、`c583837` 之后、`5b05613` 之前，已是 origin/main 祖先；807 基线 `a2279a2` 在其之前，故 B0 早已执行（origin/main 既不是 `a838e88` 也不是 `c0eb7a1`）。推送边界：`c0eb7a1 → 4f43420` 已推（含 B2），B3+docs 留本地，`4f43420` 非越权推。注：此处的 A 指执行文档的 `.raw` 真读，不是 §0 的「A 硬删分支」 |
| 版本轴与 tag | 沿用 `v0.5.1` 工作轴（未打 tag）；`v0.5.0` tag 现值 `c583837`（对象 `a552c372…`，原指 `a838e88`）；本地 / 远端各 12 个 tag，含 `v0.6.0 → 294d2a2`、`v0.6.1 → 123c5c0`（release 标签，不改锚） |
| 离屏全量 | `822 passed`（**v0.5.1 历史锚点，沿用未复测**；离屏口径，真 venv 未复测，不作 C-1 验收）。`807 → 822 = 15` 逐 commit 拆全：`c583837` 净 +1（+2/−1）、`952ab63` +1、`2b61a68` 净 0（+2/−2）、`297380c` +4、`d3c8965` +4、`123c5c0` +3、`e1ab86b` +2；`1+1+0+4+4+3+2 = 15`，无未归属项 |
| 干净 venv | `775 passed / 7 skipped / 2 failed`（合计 784）**v0.5.1 历史锚点，沿用旧测值、本轮未复测**（`/tmp/petvenv2` 已不存在）；7 skipped = **6 条目 / 7 节点**同为沿用，逐文件见 `V0_5_STATUS.md` §4.2；**不作 C-1 验收** |
| 差值 | 仅沿用上轮配对 `807 − 784 = 23`（**v0.5.1 历史锚点**；25 个用例被两个模块级 skip 折成 2 节点）；**不计算 `822 − 784`**（分母未复测，不可核对） |
| 增量归属 | `807 − 796 = 11 = 5 + 6`：`c9b4e1a` +5（GUI +4、episodes 列表 +1）+ P1/P2/P3 各 2 共 +6；无未归属项 |
| **移除 `apply_decay`** | **单列一行**：运行时调用点 N = 0；`test_revive_and_decay_floor` → `test_no_time_decay_and_revive`，1 换 1；保留 `cooldown` 与事件驱动回升 |
| 无时间衰减 | 规则口径为跨 ≥7 天不变；测试取 30 天更严；0 心仍只能由冲突打出 |
| 关系断言 | 2/85 − 50 = 2/35；2/50 + 50 = 3/0；5/0 心不溢出；单次 −80 按 −50；同场同类信号第 2 次不重复；默认单向；寒暄轮 mtime 不变 |
| 蒸馏实测 | 18 槽位 / N=5 时：每满 5 条新槽位调用 1 次；输出键数 = 本次 agents 内命中数；未知 sku 丢弃；失败不改游标下轮补写 |
| 隔离与召回 | A 的 gist 只进 A 的 `__meeting.json`；B 的 `[recall]` 不含 A 的 gist；无相似命中时注入块不含 detail 行；`[recall]` 全文无「请演得像记不清」 |
| tier | 刚蒸馏条目 `exact`，按 topic/act 真读 `.raw` 主干 detail（≤3 条 / ≤80 字）；旧条目 `fuzzy` 只回 gist；`user_explicit` 骨架永远 `exact`；纪元按蒸馏轮次推进，不用墙钟 |
| 偏离 | 上一轮「`exact` 只注入 gist」已闭合：`exact` 现在真读 `.raw`；`fuzzy` / 无命中仍只回标签 + gist，数据格式未变 |
| `[tone]` | 既有能力（v0.5.0 已交付，`source: code` 封闭表）；本批只登记，不计入本批新增 |
| `fact` 只作知识 | `LORE_GUARD` 与记忆块守卫固定声明「不是你的身世 / 不改第一人称」；`test_lore_fact_guard_keeps_knowledge_not_backstory` / `test_recall_fact_not_first_person_in_prompt` 两条自动断言 |
| 文件形态 | 只在既有 `memory_writer` 内新增函数（`_append_event` / `event_records` / `_event_detail_lines`）并扩展 `append_turn`，未新建文件 |
| 红线 | 三开关全关 `prompt 逐字一致 True`；**6 项代码零 diff + 1 项 CI 新增留痕**：`anim.py` / `arbiter.py`（属 7 项之一）/ `manifest_io.py` / `manifest.schema.json` / `effect_table.json` / `expr_state.py` 零 diff；`.github/workflows` 由 `bd79869`（build-exe.yml）、`294d2a2`（release-exe.yml）、`9f48d94` 新增于 `v0.4.0` 之后，非本批；不新增网络面 / 第四个开关 |
| 停线判定 | 「保护 7 项」停线条款因 workflows 非空触发：经本轮执行者按 `git log / git diff` 核对，改动为 CI 打包功能、未触碰 6 个受保护代码文件，**判定停线解除、保留 CI 留痕**；判定人：本轮执行者（用户授权核对），2026-12-04 |
| 工作树 | `git status`：`M desktop_pet/launch.py`、`M desktop_pet/ui_app.py`（用户既有，非本批；本批未 add）+ 两份 docs 已随本次独立 docs commit 入库；push 勿用 `git add -a` / `git commit -a` |
| B1 第 6 项 | `persona_card` 未知字段 → **整卡作废**；文档与源码（`persona_card.py:221`）同口径，已写入 `V0_5_STATUS.md` §5 |
| 沿用项 | 「跨 ≥7 天 / 测试取 30 天」「21 → 25」「`807 − 796 = 11 = 5 + 6`」沿用前批 docs 口径，本批不重复改 |
| 未闭合 | 2 个既有失败仍为 `test_v032_meeting.py:776/826`；C-1 全绿口径未闭合（真 venv 未复测）；`v0.5.0` tag 与远端未动；本批未 push、未新 tag；`fact` 断言已由 `e1ab86b` 闭合 |
