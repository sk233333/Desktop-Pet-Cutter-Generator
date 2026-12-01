# v0.5.1 边界文档：记忆蒸馏与关系层优化

> **来源**：`~/Downloads/记忆蒸馏与关系层优化交接_V0_5_1(1).md`（定稿版）。
> **授权**：用户已给「按 v0.5.1 定稿执行」的显式指令；本文是阶段 1 的零代码产物。
> **版本轴**：`v0.5.1`。状态真源以 `main` HEAD 为准，不以 `v0.5.0` tag 为准。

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
| `append_turn` | 每轮末 | 0 | `memory/.hot/<meeting_id>.jsonl`（结构化槽位，不含原文） |
| `apply_relation_delta` | `_stance` 命中信号 | 0 | `relations/<sku>__<stem>.json` |
| `distill` | 累计 N 轮（非墙钟） | 1 | `memory/` 冷层，按 sku 分键多份 gist |
| `recall` | 拼 prompt 前 | 0 | 仅返回一行 `[recall]` + 一句 gist |

槽位形状：`{"t", "meeting", "speaker", "target", "act", "stance", "topic", "raw"}`；
`act ∈ {conflict, jeer, support, interrupt, neutral}`。冷层**只在蒸馏点写一次**，不每轮重写、不硬删 `.raw`。

## 5. tier 与 `[recall]`（P3）

- `exact`（刚散会）：gist + 主干 detail + `.raw` 可回查；`fuzzy`（累积 N 轮后）：只留 gist + 一行 `[recall]`。
- 细节去向按 B：detail 从 prompt 与主档删除，`.raw` 指针保留；`raw` 命中允许升档（只改 `last_recalled`）。
- 骨架免疫模糊：`user_explicit` / 决策 / 承诺 / `fact` / 关系格子永不进模糊层；`inferred` 不参与人格。
- `familiarity` 照常涨、`known_lore` 照常解锁，detail 强度独立下降。
- `[recall]` 与 `[tone]` 同归 `source: code`，代码查封闭表；全文无「请演得像记不清」。

## 6. 红线（沿用 v0.5.0）

- 三开关独立、全关 `prompt 逐字一致 True`；不新增第四个开关。
- 保护 7 项自 `v0.4.0` 零 diff；`arbiter.py` 零 diff；`STATES` / `manifest_io.py` / schema / `anim.py` / `expr_state.py` 不碰。
- 热层 / `.raw` 不进仓库、0600；不新增网络面，蒸馏复用已启用 `chat_provider`。
- 0 心答 `2+3` 仍是 `5`；四场景 × 三口吻第 1 轮仍收敛。

## 7. 验收与提交形态

- 批次：docs 独立 commit；P1 / P2 / P3 各自 `feat + test` 同 commit；不 push，不新 tag。
- 每批：`QT_QPA_PLATFORM=offscreen python3 -m pytest -q` 全量；最后真干净 venv
  `/tmp/petvenv2` 复测并点名 `test_no_time_decay_and_revive`。
- 回执按交接文档 §14 模板填；`apply_decay` 移除单列一行，不混进「新增功能」。
