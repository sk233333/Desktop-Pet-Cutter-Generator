# 桌宠记忆系统：功能与实现

本文说明桌宠当前版本（v0.5.x）的记忆能力：用户能看到什么、数据存在哪里、每轮对话怎样写入、下一轮又怎样被召回并注入 prompt。内容按代码现状整理，涉及的主要模块是：

- [`memory_store.py`](../desktop_pet/memory_store.py)：显式长期记忆
- [`memory_writer.py`](../desktop_pet/memory_writer.py)：原文、蒸馏、召回、信任档位、会议事件
- [`relation_store.py`](../desktop_pet/relation_store.py)：心数、好感、熟悉度、印象
- [`persona_context.py`](../desktop_pet/persona_context.py)、[`persona_lore.py`](../desktop_pet/persona_lore.py)：关系段与故事段
- [`chat_worker.py`](../desktop_pet/chat_worker.py)：每轮写回与 prompt 组装
- [`memory_ui.py`](../desktop_pet/memory_ui.py)：记忆治理窗口

---

## 1. 记忆分四层

| 层 | 存什么 | 谁写 | 是否调模型 | 落点 |
| --- | --- | --- | --- | --- |
| 显式长期记忆 | 用户明确说“记住……”或模型回填 `remember` 的一句话 | 用户 / 模型回复字段 | 否 | `memory/<sku>--<stem>.json` |
| 原始对话 | 每轮用户末句 + 桌宠最终回复 | 每轮自动 | 否 | `memory/.raw/YYYY-MM-DD.jsonl` |
| 蒸馏摘要（episodes） | 从最近 N 轮原文提炼的长期事实 | 每 N 轮一次 | 是 | `memory/<scope>__owner.json` 等 |
| 关系 / 印象 | 心数、好感、熟悉度、对某人的印象、已知故事 | 每轮推进 | 否 | `relations/<scope>.json` |

`<sku>` 是形象资源名，`<stem>` 是同一形象下的分支名（没有分支时为空）。两种键格式同时存在，别混：

- 显式记忆与聊天记录用 `sku--stem`（[`memory_store.pet_key`](../desktop_pet/memory_store.py#L37-L43)）；
- 摘要、原文、关系、档位纪元用 `sku__stem`（[`memory_writer.scope_key`](../desktop_pet/memory_writer.py#L96-L99)、[`relation_store.scope_key`](../desktop_pet/relation_store.py#L57-L60)）。

### 总体数据流

```text
用户说话
   │
   ├─ ChatWorker.run()
   │     ├─ 读显式长期记忆 memory_lines(...)
   │     ├─ 读召回段 recall_block(...)
   │     ├─ 读关系段 / 故事段 context_blocks(...)
   │     └─ build_system_prompt(...) ──> 模型
   │
   └─ ChatWorker._after_turn()
         ├─ 模型给了 remember? ──> append_memory(...)
         ├─ 好感 / 熟悉度 +1 ──> save_relations(...)
         └─ memory_writer.on_turn(...)
               ├─ append_raw(...)          每轮
               └─ maybe_distill(...)       每 N 轮
                     ├─ distill_records(...) ──> 模型
                     ├─ bump_epoch(...)
                     ├─ merge_entries(...)
                     ├─ save_episodes(...)
                     └─ retry_pending(...)

会议路径（entertainment_room_ui）
   ├─ append_turn(...)                 每轮写热槽位
   ├─ distill_meeting(...)             累计 N 条新槽位 → 模型 → 按 sku 各写一份 gist
   ├─ write_meeting_digest(...)        散会兜底，不调模型
   └─ _write_impressions(...)          散会按槽位规则生成印象
```

---

## 2. 用户可见功能

### 2.1 自动记忆

自动记忆默认开启，可以在记忆窗口关闭。开启时每轮对话都会把“用户最后一句”和“桌宠最终回复”写入当天原文文件。每累计 N 轮（默认 5）调用一次模型，把最近 N 轮蒸馏成最多 4 条长期摘要。摘要不是聊天记录，而是“值得长期记住的事实”。

相关开关：

- “自动记忆”复选框：`cfg["memory_autowrite"]["enabled"]`
- 蒸馏间隔：`cfg["memory_autowrite"]["distill_every"]`，范围 1–50，默认 5

关闭“自动记忆”时，`on_turn()` 直接返回 0，**不写原文、不调模型**。显式“记住”不受这个开关影响。

### 2.2 显式记住

两条入口：

1. 用户对桌宠说“记住：我不吃香菜”，模型在 JSON 回复里填 `remember` 字段；
2. 用户在记忆窗口点“新增”，直接写一条长期记忆。

模型回复中的 `remember` 由 [`chat_worker._after_turn`](../desktop_pet/chat_worker.py#L265-L298) 取走，调用 `append_memory(pet_key(sku, stem), remember)`。这一步**不看三个记忆开关**——即使自动记忆、关系、人设全部关闭，显式记忆也会落盘，否则用户在记忆窗口里永远看不到。

存储层会静默丢弃空文本和完全重复的内容；最多保留 50 条，超出后从最旧的开始丢。

### 2.3 记忆窗口

窗口标题是“长期记忆”，分两个页签。

**“记忆”页**把该桌宠的所有本地记录汇总成一张列表，按时间升序：

| 徽标 | 来源 | 能否编辑 |
| --- | --- | --- |
| `[长期]` | 显式长期记忆 | 可以 |
| `[摘要]` | 对主人的 episodes | 可以 |
| `[群聊]` | 会议 episodes | 可以 |
| `[对 XXX]` | 对另一只桌宠的 episodes | 可以 |
| `[对话]` | `.raw` 原文 | 只读，可删除 |

可执行的操作：

- 搜索关键词过滤；
- 全选 / 取消；
- 新增一条长期记忆；
- 编辑选中一条（原文行会提示“对话原文只读”）；
- 删除选中；
- 清空这只桌宠：长期记忆 + 全部摘要文件 + 原文；
- 重置这只桌宠：在清空基础上再删聊天记录、关系文件、档位纪元文件、该 scope 的 pending 队列。

**“关系”页**显示每个对象的心数、熟悉度、`source`、对方对我的心数（双向）、印象文本，以及“已知对方故事 N 条”。心数在这里是**只读**的，界面明确提示“只能靠对话逐步提升”。另有“编辑人设…”入口。

### 2.4 召回与四种信任表达

记忆不是整段塞进 prompt。每轮最多挑 **3 条**相关摘要，每条各带一行机器可读的 `[recall]` 元信息和一句自然语言表达；只有第一条总是保留，其余条目需要达到最低相似度。四档表达由代码查表决定，模型不能自行升级：

| 档位 | 触发条件 | 注入文案 |
| --- | --- | --- |
| `exact` | 显式事实，或条目属于当前蒸馏纪元 | `对方提过：{gist}` |
| `fuzzy` | 条目属于旧纪元 | `好像聊过：{gist}；具体细节记不太清了。` |
| `ghost` | 没有有效条目，但存在已作废的相似旧条目 | `印象里确实有过这回事，但具体说不清了。` |
| `none` | 用户在问记忆类问题，且完全无命中 | `这事我没记着。` |

`exact` 档在会议场景下还会额外带最多 3 条事件 detail。`fuzzy` 条目在命中强 cue（会议主干可回读，或与 gist 相似度 ≥ 0.60）时会写回当前纪元并当轮升回 `exact`；`ghost` 只有带 `meeting` 且能回读主干时才复活，否则只给一句、不泄露旧文本。

### 2.5 关系与印象

每轮对话都会推进“对主人”的关系，即使“关系”开关是关的：

- 熟悉度 +1；
- 好感 +1（从初始 50 到 100 需要 50 轮，升 1 心）；
- 好感跨过 100 时心数 +1，低于 0 时心数 −1；
- 心数上限 5、下限 0，初始 2 心、初始好感 50。

“关系”开关打开后，system prompt 会多出 `[relation]` 行和 `[tone]` 口吻档；对非主人对象还会带 `[impression]`。心数本身只由代码维护，模型只读，不能回写。

印象目前在会议散会时自动产出：`_write_impressions()` 按本场槽位给每位同场者写一句规则模板（例如“聊「谁该睡键盘」时对方顶过嘴；狗子说「……」。”），不调模型。单聊路径暂时没有自动产出印象的写入方。

### 2.6 故事（lore）解锁

人设卡可以带“故事段”。故事段是否注入由三个条件共同决定：

1. `persona_v5.enabled` 打开；
2. 用户当前输入命中了该段的触发词；
3. 心数与熟悉度达到该段自己的 `min_hearts` / `min_familiarity`。

注入时最多选 3 段。关系文件里的 `known_lore` 只表示“知道这件事”，**不会自动进 prompt**；它主要用于双向 0 心时的“互揭短”提示和治理窗口展示。

### 2.7 会议记忆

多只桌宠开会或娱乐讨论时，除了单聊的三层记忆，还有五类会议数据：

- **热槽位**：`.hot/<meeting_id>.jsonl`，每轮一条结构化记录（说话人、对象、act、topic、say），最多 5000 条，配 `.cursor` 游标；
- **常规蒸馏**：`distill_meeting()` 每累计 N 条新槽位调用一次模型，按每个参会 sku 各写一份视角化 gist，成功后把游标推进到当前槽位数；失败不改游标，下一批还会带上；
- **散会兜底**：`write_meeting_digest()` 不调模型，给每位参会者写一条“主题 + 自己第一句 + 另一位第一句”的摘要。它保证短会也有基本认识，不替代常规蒸馏；
- **事件原文**：只有 `act != neutral` 的轮，才把 `detail` 追加到 `.raw`，`id` 用 `#turn` 与热槽位对齐；
- **印象**：散会时 `_write_impressions()` 按槽位规则给每对同场者写一句，不调模型。

散会时即使不足 N 轮、从未触发过模型蒸馏，也会由 [`write_meeting_digest`](../desktop_pet/memory_writer.py#L1089-L1149) 写兜底摘要。

---

## 3. 存储布局

默认根目录：

```text
~/.config/desktop_pet/
├── agent.json                       # 开关配置
├── memory/
│   ├── <sku>--<stem>.json           # 显式长期记忆
│   ├── <scope>__owner.json          # 对主人的 episodes
│   ├── <scope>__meeting.json        # 会议 episodes
│   ├── <scope>__pet__<other>.json   # 对另一只桌宠的 episodes
│   ├── <scope>.tier                 # 蒸馏档位纪元
│   ├── .raw/
│   │   └── YYYY-MM-DD.jsonl         # 原文 + 会议事件原文
│   ├── .pending/
│   │   └── pending.jsonl            # 蒸馏失败暂存
│   └── .hot/
│       ├── <meeting_id>.jsonl       # 会议热槽位
│       └── <meeting_id>.cursor      # 会议游标
├── relations/
│   └── <scope>.json                 # 心数 / 好感 / 熟悉度 / 印象
└── lore/
    └── <scope>.json                 # 人设故事段
```

`<scope>` = `sku__stem`。所有记忆文件写入后都会 `chmod 0600`；JSON 文件用“同目录临时文件 + `os.replace`”原子替换，避免写一半。

---

## 4. 数据结构

### 4.1 显式长期记忆

[`memory_store.append_memory`](../desktop_pet/memory_store.py#L126-L150) 写入：

```json
{
  "sku": "cat--gray",
  "entries": [
    {"text": "我不吃香菜", "at": "2026-12-07T10:20:30"}
  ]
}
```

上限 `MAX_ENTRIES = 50`，单条 `MAX_TEXT = 200`。读取时任何损坏、结构不对都按空记忆处理，不抛异常。注入 prompt 时只取最后 8 条。

### 4.2 原文记录

每行一条 JSON：

```json
{
  "at": "2026-12-07T10:20:30",
  "scope": "cat__gray",
  "peer": "owner",
  "user": "我今天加班到十点",
  "reply": "那也太累了，早点睡。",
  "affinity": 1
}
```

`affinity` 只有本轮好感真的发生变化时才写，用于记忆窗口展示“这轮之后好感 +1”。

### 4.3 Episode

```json
{
  "text": "主人最近经常加班，晚上十点后才回家",
  "at": "2026-12-07T10:25:00",
  "importance": 3,
  "source": "observed",
  "active": true,
  "epoch": 2,
  "key": "owner_work_hours"
}
```

可选字段：

- `key`：同一主题的稳定键，用于“新版本替换旧版本”；
- `supersedes` / `superseded_by`：新旧文本互指；
- `topic`、`meeting`：会议摘要用；
- `unverified`：来源为 `inferred` 时强制为 `true`。

文件外层：

```json
{
  "spec": "desktop_pet_episodes",
  "spec_version": "1.0",
  "scope": "cat__gray",
  "kind": "owner",
  "other": "",
  "entries": []
}
```

`kind` 只有 `owner` / `meeting` / `pet` 三种，对应三个物理文件，互相隔离。

### 4.4 关系文件

```json
{
  "spec": "desktop_pet_relations",
  "spec_version": "1.1",
  "sku": "cat",
  "stem": "gray",
  "hearts": {"owner": 2, "dog::brown": 3},
  "affinity": {"owner": 50, "dog::brown": 72},
  "familiarity": {"owner": 12, "dog::brown": 8},
  "impressions": {"dog::brown": "嘴硬但会帮忙"},
  "known_lore": ["childhood"],
  "cooldown": {},
  "sources": {"owner": "code"},
  "last_event_at": {},
  "updated_at": "2026-12-07T10:25:00",
  "source": "code"
}
```

`hearts[target]` 表示“我眼里的 target”。A 对 B 与 B 对 A 是两份文件，互不相同。

---

## 5. 写入链路

### 5.1 每轮入口

[`ChatWorker._after_turn`](../desktop_pet/chat_worker.py#L265-L298) 按固定顺序做三件事：

1. **显式记忆**：回复里有 `remember` 就 `append_memory(...)`。
2. **关系推进**：`ensure_relations(...)` 补初始键，`apply_familiarity(..., 1)`、`apply_affinity_delta(..., 1)`，有变化才 `save_relations(...)`。
3. **自动记忆**：`memory_writer.on_turn(...)`，其中 `provider` 只在“自动记忆”打开时传入。

三个步骤各自包在 `try/except` 里。任何一步失败都不会影响气泡；记忆是旁路，不是主链路。

### 5.2 `on_turn`

[`memory_writer.on_turn`](../desktop_pet/memory_writer.py#L785-L795)：

```python
def on_turn(cfg, sku, stem="", user="", reply="", peer="owner",
            kind="owner", other="", provider=None, now=None,
            root=None, affinity=0) -> int:
    if not auto_write_enabled(cfg):
        return 0
    append_raw(sku, stem, peer, user, reply, now, root, affinity)
    if provider is None:
        return 0
    return maybe_distill(sku, stem, kind, other, provider,
                         distill_every(cfg), root, now)
```

关键点：

- 开关关闭 → 零写盘、零模型调用；
- 没有 provider → 只写原文，不蒸馏；
- 有 provider → 每次 `on_turn` 都调 `maybe_distill`，但是否真的蒸馏由“累计轮数是否能被 N 整除”决定。

### 5.3 `maybe_distill`

[`maybe_distill`](../desktop_pet/memory_writer.py#L755-L782) 的逻辑：

```text
total = count_raw(scope)
if total > 0 and total % cap == 0:
    records = 最近 cap 轮原文
    items = 模型蒸馏(records)
    失败 -> 写 pending，返回
    成功 -> epoch = bump_epoch()
             给每条 item 写 epoch
             entries = load_episodes(...)
             save_episodes(merge_entries(entries, items))
written += retry_pending(...)
```

注意两点：

- 蒸馏窗口是“最近 N 轮”，不是“从上次蒸馏到现在的增量”；
- `retry_pending()` **每轮都会执行**，所以 pending 里的旧记录不必等到下一次整除轮才补写。

会议路径不用 `maybe_distill`：它走 `distill_meeting()`，按 `.cursor` 之后的**新增槽位**累计到 N 条才调模型，成功后把游标推到当前槽位数；失败不动游标。这里是增量蒸馏，和单聊的“最近 N 轮”窗口不是同一套。

### 5.4 蒸馏提示词与输出格式

[`distill_prompt`](../desktop_pet/memory_writer.py#L368-L386) 要求模型：

- 只保留持久事实、关系变化、承诺、冲突；
- 丢弃寒暄和一次性信息；
- 同一主题用同一个 `key`；
- 没有可记内容时输出 `[]`。

输出必须是严格 JSON 数组，每项：

```json
{"text": "...", "importance": 1, "source": "observed", "key": "可选"}
```

- `importance` 夹到 1–5；
- `source` 只接受 `user_explicit` / `observed` / `inferred`；
- `inferred` 会强制标成 `unverified`，并且**永不参与召回**。

蒸馏只抽持久事实、关系变化、承诺、冲突，不抽“印象/看法”。印象由会议散会时的规则模板单独写入，单聊目前没有自动产出。

[`parse_distilled`](../desktop_pet/memory_writer.py#L347-L366) 会去掉 ```json 围栏，也接受 `{"items": [...]}` 包裹；超过 4 条只取前 4 条；格式不合法直接抛 `ValueError`，由上层写入 pending。

---

## 6. 去重与版本替换

[`similarity`](../desktop_pet/memory_writer.py#L416-L423) 不引入嵌入模型，只用两种字符二元组 Jaccard：

1. 原始文本；
2. NFKC 归一 + 近义词替换后的文本。

最终取两者较大值。近义词组只做多字替换，例如“喜欢/喜爱/中意”“猫/猫咪/小猫”，避免单字替换误伤。

[`merge_entries`](../desktop_pet/memory_writer.py#L577-L599) 的规则：

- 与任一 `active=True` 条目相似度 ≥ `DEDUP_RATIO`（0.92）→ 丢弃新条目；
- 新条目带 `key`，且已有同 `key` 的活跃条目 → 旧条 `active=False`，写 `superseded_by`；新条写 `supersedes`；
- 旧条目**不删除**，保留下来给 GHOST 档和治理窗口；
- 到 200 条上限时优先丢最旧的 active 条目，并为 `active=False` 的 GHOST 指针保留约 1/5 配额。

因此“换工作”“搬家”这类会变化的事实，推荐让模型用同一个 `key`，历史版本仍在文件里，但不会参与正常召回。

---

## 7. 召回评分

[`recall`](../desktop_pet/memory_writer.py#L602-L640) 先过滤，再打分：

过滤掉：

- `active=False`；
- `source="inferred"` 或 `unverified=True`；
- 空文本。

单条得分：

```text
score = 0.5 * 相似度
      + 0.2 * 新鲜度
      + 0.2 * 重要度
      + 0.1 * 关系系数
```

其中：

- 相似度：`similarity(query, text)`；
- 新鲜度：`1 / (1 + 天数 / 30)`，时间解析失败按 30 天；
- 重要度：`importance / 5`；
- 关系系数：`clamp(relation, 0, 5) / 5`。

选中一条后，对剩余条目再做冗余惩罚：

```text
score -= 0.3 * max(与已选条目的相似度)
```

然后重新排序取最高。单聊召回最多取 3 条：第一条总是保留，其余条目需与 query 相似度 ≥ 0.05 才同轮注入。

---

## 8. 信任档位与 `[recall]` 段

### 8.1 档位判定

[`tier_of_entry`](../desktop_pet/memory_writer.py#L744-L752)：

```text
source == "user_explicit"                    -> exact
当前 epoch > 0 且 entry.epoch == 当前 epoch  -> exact
其余                                          -> fuzzy
```

“当前 epoch”来自 `<scope>.tier` 文件，每次成功蒸馏调用一次 [`bump_epoch`](../desktop_pet/memory_writer.py#L725-L741) 加 1。所有本轮新条目都写这个 epoch。因此：

- 刚蒸馏出来的摘要 → `exact`；
- 下一次蒸馏发生后，同一批变旧 → `fuzzy`；
- 显式事实永远 `exact`。

这是刻意的“淡化路径”：不是删掉旧记忆，而是让它的表达从“你说过”退成“好像聊过”。

### 8.2 无有效命中时

[`recall_block`](../desktop_pet/memory_writer.py#L1179-L1229) 的处理顺序：

1. `recall(entries, query, 3)` 无结果（所有条目都已作废）时继续；
2. [`ghost_entry`](../desktop_pet/memory_writer.py#L440-L454) 在 `active=False` 的非 inferred 条目里找相似度 ≥ 0.20 的最高一条 → `ghost`；若该条带 `meeting` 且能回读事件主干，则复活并当轮按 `exact` 输出；
3. 如果输入命中记忆类问句正则（`还记不记得`、`忘了`、`记不记着` 等）→ `none`；
4. 否则整段不注入，返回空串。

“没记忆”不等于“硬说没记忆”：普通聊天里没有命中就什么都不加；只有用户明确问“你还记得吗”才回 `none` 档。

### 8.3 输出格式

多条目同轮命中时，每一条各自输出一组 `[recall]` 头 + 自然语言；exact 条目各自带自己的事件 detail。下面是单条的格式：

```text
[recall] tier: exact | strength: 0.62 | scope: 2026-12 | raw: #12,#13 | source: code
对方提过：主人最近经常加班，晚上十点后才回家
conflict cat->dog：你又抢我键盘
```

- 第一行是纯值，供模型判断可信度；
- 第二行是自然语言；
- `exact` 且条目带 `meeting` 时，最多再跟 3 条事件 detail；
- `raw` 字段列出事件 detail 的 `id`，没有就是 `none`。

---

## 9. prompt 注入链路

[`ChatWorker.run`](../desktop_pet/chat_worker.py#L300-L323) 的顺序：

```python
rel_block, lore_block = context_blocks(cfg, sku, stem, user_text)
memories = list(self.memories or [])          # 显式长期记忆，最多 8 条
if auto_write_enabled(cfg) and recall_skill_enabled(cfg):
    block = memory_writer.recall_block(cfg, sku, stem, user_text)
    if block:
        memories.append(block)
persona_text = persona_block(sku, cfg, stem=stem)
owner_text = owner_block(sku, stem=stem)
sys_msg = build_system_prompt(
    self.persona, self.allowed, memories,
    persona_block=persona_text,
    relation_block=rel_block,
    lore_block=lore_block)
```

[`build_system_prompt`](../desktop_pet/chat_contract.py#L87-L142) 的固定顺序是：

```text
人设卡
→ [relation] / [tone] / [impression]
→ [lore]
→ 当前时间
→ 已知的长期记忆
```

`memories` 列表里的每一项都会渲染成 `- 内容`。也就是说，`[recall]` 段和显式长期记忆最终都落在同一个“已知的长期记忆”区块里，`[recall]` 自带的两行文本会作为其中一项出现。

`recall_skill_enabled(cfg)` 允许已选中的记忆 skill 用 `recall=false` 单独关掉召回段，但不影响原文写入和蒸馏。

---

## 10. 关系推进与口吻

### 10.1 好感与心数

主人与会议对象共用同一个 `apply_affinity_delta`，但驱动策略不同：

| 对象 | 驱动 | 步长 | 频率 |
| --- | --- | --- | --- |
| 主人 | 每轮对话 | +1 | 每轮，且不受 `relation.enabled` 控制 |
| 会议同场者 | 表态事件 | ±50 | 每对每场每类信号最多 1 次；中性轮零写入 |

两种驱动都**没有时间衰减**；“没遇到”就是没有写入，不是自动下降。召回评分里的新鲜度只作用于检索排序，和关系层无关。

[`apply_affinity_delta`](../desktop_pet/relation_store.py#L404-L439)：

```text
value = affinity + delta          # delta 先夹到 ±50
if value >= 100:
    if hearts < 5: hearts += 1; value -= 100
    else: value = 99
elif value < 0:
    if hearts > 0: hearts -= 1; value += 100
    else: value = 0
```

默认每轮 +1 只适用于主人，所以从 50 到 100 需要 50 轮，升 1 心；从 100 继续累计到 200 再升第 2 心。会议对象不是每轮 +1，而是上面的 ±50 事件驱动。

### 10.2 熟悉度

[`apply_familiarity`](../desktop_pet/relation_store.py#L460-L475) 每轮 +1，上限 9999。它主要服务于 lore 解锁门槛，不直接显示成“等级”。

### 10.3 口吻档

[`tone_block`](../desktop_pet/relation_store.py#L308-L321) 按心数给 6 档行为规则：0 心极短句、不主动；5 心主动搭话、可玩笑。口吻段只在 `persona_v5.enabled` 打开时注入，只调形式，不改事实层。

### 10.4 冲突与回升

- [`conflict_signal`](../desktop_pet/relation_store.py#L534-L545)：只读既有 `_stance` 和少量措辞标记，不调模型；
- 会议实际接线在 `entertainment_room_ui._relation_turn`：`disagree` / 冲突措辞 → `affinity -50`，`agree` → `+50`，每对每场每类信号只占一次（`claim_signal`）。心数只在好感跨 100 / 0 时变化，所以**不会**同时扣 50 好感和 1 心；
- [`apply_conflict`](../desktop_pet/relation_store.py#L442-L457)：定义是“单场每对最多 −1 心”，但当前桌面端没有调用点，只有测试直接调用；不要把它当成线上路径；
- [`note_calm`](../desktop_pet/relation_store.py#L478-L491)：在带信号的轮后累加，连续 3 次带信号轮（不是任意寒暄轮）触发回升；
- [`apply_revive`](../desktop_pet/relation_store.py#L494-L508)：同场每对最多 +1 心，不超过 5。

### 10.5 印象

[`set_impression`](../desktop_pet/relation_store.py#L276-L290) 写一段最多 80 字的印象。关系开关打开且对象不是主人时，`relation_section` 会把它注入成 `[impression] 对XXX的现有印象：...`。治理窗口关系页也会展示。

写入方当前只有会议散会的 `_write_impressions()`：按本场槽位生成规则模板，不调模型；单聊没有自动印象产出。

---

## 11. 会议记忆细节

### 11.1 热槽位

[`append_turn`](../desktop_pet/memory_writer.py#L842-L874) 每轮写一条：

```json
{
  "t": 12,
  "meeting": "m_20261207",
  "speaker": "cat",
  "target": "dog",
  "act": "jeer",
  "stance": "disagree",
  "topic": "谁该睡键盘",
  "raw": "#12",
  "say": "你昨天已经霸占一整天了"
}
```

- `act` 只接受 `conflict` / `jeer` / `support` / `interrupt` / `neutral`；
- `say` 是截断后的发言，供蒸馏；
- 只有 `act != neutral` 才额外写 `.raw` 事件原文；
- 上限 5000 条，游标在 `.cursor`。

### 11.2 事件原文与回查

事件原文追加到当天 `.raw/YYYY-MM-DD.jsonl`：

```json
{
  "at": "2026-12-07T10:30:00",
  "id": "#12",
  "meeting": "m_20261207",
  "speaker": "cat",
  "target": "dog",
  "act": "jeer",
  "topic": "谁该睡键盘",
  "detail": "你昨天已经霸占一整天了"
}
```

回查键是 `(meeting, id)`，不另建映射表。`_event_detail_lines` 只在 `exact` 档使用，按当前输入与 `topic + detail` 的相似度取最多 3 条。

### 11.3 常规蒸馏

[`distill_meeting`](../desktop_pet/memory_writer.py#L1040-L1081) 是会议主蒸馏路径：

```text
slots  = load_slots(meeting_id)
cursor = read_cursor(meeting_id)
pending = slots[cursor:]
if len(pending) < need and not force: return
views = 模型(views_prompt(pending, allowed, names))   # 每个 sku 一份视角
for sku, view in views:
    bump_epoch(sku)
    写 meeting episode: key=meeting:<id>, source=observed, importance=3
_write_cursor(meeting_id, len(slots))
```

- 按**新增槽位**累计，不是“最近 N 轮”；
- 输出是每个 sku 各自的 gist，不是一份摘要发给所有人；
- 模型失败或解析失败时整批放弃，游标不动，下次重试；
- 接口留了 `force=True` 用于“把剩余槽位补蒸一次”，但当前散会 UI 没有传，短会由 `write_meeting_digest` 兜底。

### 11.4 散会兜底摘要

[`write_meeting_digest`](../desktop_pet/memory_writer.py#L1089-L1149) 不调模型，按参会者逐个写 meeting episode：

```text
和狗子讨论了「谁该睡键盘」；我说「你昨天已经霸占一整天了」；狗子说「……」
```

- `key = digest:<meeting_id>`；
- `epoch` 取当前纪元；
- 下一次蒸馏推进纪元后，这条摘要从 `exact` 退回 `fuzzy`，属于设计好的淡化，不是删除。

---

## 12. 配置开关与 skill

| 配置键 | 默认 | 作用 |
| --- | --- | --- |
| `memory_autowrite.enabled` | 开 | 自动写原文 + 蒸馏，以及是否注入 `[recall]` |
| `memory_autowrite.distill_every` | 5 | 每多少轮蒸馏一次，1–50 |
| `relation.enabled` | 关 | 是否注入 `[relation]` / `[tone]` / `[impression]` |
| `persona_v5.enabled` | 开 | 是否注入 `[tone]` 与 `[lore]` |

补充：

- 关系推进本身不受 `relation.enabled` 控制，否则默认配置下心数会永远停在初始值；
- 显式“记住”不受任何开关控制；
- 已选记忆 skill 可以覆盖蒸馏间隔或关闭召回段。

### 12.1 skill 机制

[`skills.py`](../desktop_pet/skills.py) 是真实的声明式 skill 系统，不是只有开关名：

- 两类 `kind`：`persona` / `memory`；
- 存储：`<config>/skills/<kind>/<name>.json`，权限 0600；
- 只读 JSON，不 `exec`、不 `eval`、不加载 Python；
- 可通过 `install_skill(source)` 安装，`list_skills(kind)` 列出；
- `agent.json` 的 `skills.persona` / `skills.memory` 选择当前使用的 skill，空串表示关闭；
- 内置 4 个：`persona_form`（性格形式优先）、`persona_full`（性格 + 故事）、`memory_default`（默认冷层节奏）、`memory_every_turn`（每轮蒸馏）。

`memory` skill 的可调参数只有两个：

| 参数 | 作用 |
| --- | --- |
| `distill_every` | 覆盖 `memory_autowrite.distill_every`，1–50 |
| `recall` | `false` 时单聊不注入 `[recall]` 段，但仍写原文 / 蒸馏 |

`persona` skill 的 `suppress_lore` / `emphasize_form` 控制是否压住故事段、是否只表现性格形式。

---

## 13. 隐私、安全与失败降级

### 13.1 落盘前脱敏

[`redact`](../desktop_pet/memory_writer.py#L176-L181) 在写入前去掉：

- `http://` / `https://` / `www.` 开头的 URL；
- 常见 key 形状：`sk-...`、`AKIA...`、`ghp_...`。

原文整段截断到 300 字，episode 文本截断到 200 字，会议 `say` 截断到 200 字，`detail` 截断到 80 字。脱敏是最后一道，不替代“字段白名单”。

### 13.2 权限与原子写

- 所有记忆、关系、档位文件写后 `chmod 0600`；
- JSON 文件用 `.tmp<pid>` + `os.replace`；
- JSONL 用追加写，不做整文件重写；
- 删除原文行时重写整个日期文件，空文件直接 unlink。

### 13.3 降级策略

| 失败点 | 行为 |
| --- | --- |
| 自动记忆关闭 | `on_turn` 零写盘 |
| 没有 provider | 只写原文 |
| 蒸馏模型报错 / 输出不合法 | 原文入 `.pending/pending.jsonl`，下轮重试 |
| 原文写失败 | 打一次 stderr 警告，继续对话 |
| episodes 读取失败 | 按空列表处理 |
| 关系读取失败 | 按初始值处理，不写盘 |
| 任意记忆 / 关系异常 | `chat_worker` 吞掉，不影响气泡 |
| 召回段异常 | 按“没有记忆”处理 |

设计原则是：记忆是增强项，不能成为对话主链路的故障点。

---

## 14. 测试与扩展点

相关测试文件：

- `tests/test_v050_persona_memory_relation.py`
- `tests/test_v052_b4_memory_impression.py`
- `tests/test_v052_b5_skills.py`
- `tests/test_agent_memory.py`
- `tests/test_v039_chat_history.py`
- `tests/test_v050_gui.py`

常见扩展点：

1. **换相似度算法**：只改 [`similarity`](../desktop_pet/memory_writer.py#L416-L423)，召回、去重、GHOST、事件匹配会一起生效。
2. **换召回权重**：只改 [`recall`](../desktop_pet/memory_writer.py#L602-L640) 的四个系数，保持总和为 1 即可。
3. **新增信任档**：同时改 `TRUST_TIERS`、`TRUST_EXPRESSIONS`、`tier_of_entry` 和 `recall_block` 的分支。
4. **新增记忆类别**：在 `episodes_path` 增加 kind，在 `list_episode_files` 和 `memory_ui._badge` 注册徽标。
5. **改蒸馏粒度**：调 `distill_every` 或替换 `distill_prompt`；输出仍必须满足 `parse_distilled` 的 JSON 约束。
6. **接入外部存储**：`memory_writer` 和 `relation_store` 都是零 Qt、零网络的纯逻辑模块，只要保持函数签名即可替换底层路径。

---

## 15. 已知限制与口径说明

以下是当前代码的硬限制，不是待办承诺：

1. ~~**单条召回**~~（已补）：单聊每轮最多注入 3 条摘要，第一条总保留，其余需相似度 ≥ 0.05。
2. ~~**升档只接在 exact**~~（已补）：`fuzzy` 命中强 cue 时写回当前纪元并升回 `exact`；带 `meeting` 的 `ghost` 能回读主干时复活。
3. **没有独立 tombstone 层**：`ghost` 依赖 `active=False` 的 superseded 旧条目且相似度 ≥ 0.20；“连相似旧条目都没有、只记得曾有过”表达不出来。
4. **硬驱逐**：episodes 到 200 条上限时优先丢最旧 active，并为 GHOST 指针保留约 1/5 配额；显式记忆仍保留 50 条，超出直接丢。显式记忆注入只取最后 8 条，这是显示上限，不是删除。显式记忆没有 supersede / tombstone 语义，所以不适用 GHOST 指针承诺。
5. **字面去重**：字符二元组 Jaccard + 近义词表，阈值 0.92；语义近但字面远的既不合并，也不保证召回。
6. **inferred 不召回**：`source=inferred` 强制 `unverified`，等于只落盘、不参与召回。
7. **单聊蒸馏窗口非增量**：取“最近 N 轮”，靠 `total % cap == 0` 触发；会议路径才是按 `.cursor` 的增量蒸馏。
8. **两种键并存**：显式记忆 / 聊天记录用 `sku--stem`，摘要 / 关系 / lore 用 `sku__stem`，跨模块取数需要转换。
9. **印象产出面窄**：只有会议散会按规则模板写印象；单聊不产出，蒸馏提示词也不抽“看法/印象”。
10. **无向量召回**：召回仍是字符相似度 + 时间/重要度/关系加权，不是嵌入检索。
11. **兜底摘要仍是模板**：`write_meeting_digest` 不调模型，只保证短会也有基本认识；常规会议应看 `distill_meeting` 的模型 gist。

两条口径说明，避免误读：

- **时间衰减只属于召回排序**：`recency = 1/(1+天数/30)` 只影响“选哪条记忆”，关系层没有时间衰减。
- **关系有两套驱动但共用一套数据**：主人每轮 +1；会议对象按表态 ±50、每对每场每类信号一次。`apply_conflict` 当前没有桌面端调用点，所以不存在“−50 好感又 −1 心”的重复计分。

---

## 16. 代码索引

| 能力 | 入口 |
| --- | --- |
| 显式长期记忆 | [`memory_store.py`](../desktop_pet/memory_store.py) |
| 每轮写回 | [`chat_worker.py#L265-L298`](../desktop_pet/chat_worker.py#L265-L298) |
| prompt 注入 | [`chat_worker.py#L300-L323`](../desktop_pet/chat_worker.py#L300-L323)、[`chat_contract.py#L87-L142`](../desktop_pet/chat_contract.py#L87-L142) |
| 原文 / 蒸馏 / 召回 | [`memory_writer.py`](../desktop_pet/memory_writer.py) |
| 关系与口吻 | [`relation_store.py`](../desktop_pet/relation_store.py) |
| 关系段 / 故事段 | [`persona_context.py`](../desktop_pet/persona_context.py)、[`persona_lore.py`](../desktop_pet/persona_lore.py) |
| 治理窗口 | [`memory_ui.py`](../desktop_pet/memory_ui.py) |