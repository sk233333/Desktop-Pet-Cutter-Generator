---
doc: v0_5_2_b4_b5_boundary
project: Desktop-Pet-Cutter-Generator
generated_at: 2026-12-05
authorization: "用户显式授权：『把没整完的全部整完成』，并在选项中选择 B4 + B5 全做、只本地提交不推送。"
source_doc: "记忆功能缺口补充执行文档 §2 B4 / B5"
---

# v0.5.2 B4 / B5 边界文档

本文件只定义这两批的落点、验收口径与能力边界。B4 先于 B5，各自 `feat+test`
一个提交，文档单独提交；不推送。

## 0. 共同约束

- 不新增 Python 依赖，不引入第三方嵌入 / 向量库 / 在线模型。
- 不改变既有保护项：`anim.py`、`arbiter.py`、`manifest_io.py`、
  `manifest.schema.json`、`effect_table.json`、`expr_state.py` 零 diff。
- 三个既有开关（`persona_v5` / `memory_autowrite` / `relation`）全关时，
  prompt 仍与 v0.4.0 逐字一致；B4/B5 只在各自开关或已选 skill 下生效。
- 所有“说不清 / 不确定”由代码查表决定，manifest 里标 `source: code`，
  不交给模型自评，不新增第二层情绪状态机。
- 文档数字必须来自实测；没有证据的一律写“未验证”。

## 1. B4：记忆印象层

### 1.1 四档信任表达（代码查表）

| 档 | 触发 | 代码输出 |
|---|---|---|
| `exact` | `user_explicit`，或条目纪元 == 当前纪元 | `对方提过：<gist>`，exact 再取 K=3 条主干 detail |
| `fuzzy` | 纪元落后 | `好像聊过：<gist>；具体细节记不太清了。`，不给 detail |
| `ghost` | 只命中 inactive / superseded 条目 | `印象里确实有过这回事，但具体说不清了。`，不给 gist、不给 detail |
| `none` | 无任何条目，且当前输入是记忆问句 | `这事我没记着。` |

- 表达表是常量字典 `TRUST_EXPRESSIONS`，`recall_block` 输出行追加
  `| source: code`。
- `none` 只在输入命中记忆问句线索（还记得 / 记得 / 记不记得 / 忘了 / 记不记着）
  时输出；普通闲聊无记忆不注入噪声。
- 保留 B2 既有保证：模糊档被追问不出现新的人名 / 日期 / 型号；无相似命中
  仍只回标签 + gist；exact detail ≤3 条、每条 ≤80 字。

### 1.2 tombstone / GHOST 层

- 旧的被 `superseded` 条目不删除，继续以 `active:false` 留在 episodes 里，
  这就是 tombstone。
- `recall()` 仍不召回 inactive 条目；`recall_block` 在无 active 命中时单独
  扫描 inactive 条目，相似度 ≥ `GHOST_MIN_SIM`（0.20）才判 ghost。
- ghost 不泄露已作废内容，只表达“曾存在过但说不清”。

### 1.3 语义去重

- 不引入嵌入模型。做法是本地归一化 + 小词表：
  `NFKC` 归一、英文小写、多字近义词映射（喜欢/喜爱/中意、讨厌/反感、
  猫咪/小猫、狗狗/小狗、居住/住在、上班/工作、朋友/好友等），
  再算字符二元组 Jaccard。
- `similarity` 取“原始二元组”和“归一后二元组”的较大值；否定词保留，
  `我喜欢猫` 与 `我不喜欢猫` 不会因归一被合并。
- 能力边界如实标注：这是词表 + 字符重叠，不是语义嵌入；同义改写覆盖
  表内词，表外改写仍按字符重叠处理。

### 1.4 episodes 语义召回

- `recall_block` 已接入单聊 prompt；B4 用 1.3 的归一相似度提升召回命中，
  并用测试证明“喜欢猫 → 喜爱猫咪”的改写能召回同一 episode。
- 娱乐讨论房间本批不新增召回注入；这是已登记边界，不在 B4 偷偷扩大。

## 2. B5：人设 skill / 记忆 skill

### 2.1 形态

- skill 是**声明式 JSON**，不是可执行插件；不 `exec`、不 `eval`、
  不加载任意 Python，避免把配置目录变成代码执行面。
- 存放：`~/.config/desktop_pet/skills/<kind>/<name>.json`（0600）。
- 选中：`agent.json` 的 `skills.persona` / `skills.memory`；缺省 /
  未写 = `persona_form` / `memory_default`，显式空串 = 关闭。
- 内置 skill 不落盘，作为只读候选；同名安装文件覆盖内置。

### 2.2 封闭 schema

```json
{
  "spec": "desktop_pet_skill",
  "spec_version": "1.0",
  "kind": "persona",
  "name": "persona_form",
  "title": "性格形式优先",
  "prompt": "可选，<=300 字",
  "params": {"suppress_lore": true}
}
```

- persona 允许参数：`suppress_lore`（bool）、`emphasize_form`（bool）。
  生效：`persona_block` 追加 `prompt`；`suppress_lore` 时 `lore_section` 返回空。
- memory 允许参数：`distill_every`（1–50 的整数）、`recall`（bool）。
  生效：覆盖 `memory_writer.distill_every` 的冷层蒸馏周期；`recall=false`
  时单聊不注入 `recall_block`。
- 未知字段 / 未知参数 / 非法类型整份作废，不部分生效。

### 2.3 与“每次对话结束改 memory”的关系

- 现有实现是：每轮写 `.hot` / `.raw`，冷层每 N 轮蒸馏。该口径偏移已在
  v0.5.0 登记，B5 不偷偷改回“每次对话结束”。
- 记忆 skill 只把“蒸馏周期 / 是否召回”变成可安装可替换的策略；
  `memory_every_turn` 只是把 `distill_every` 显式设为 1 的可选 skill，
  默认不选，因此默认行为不变。

### 2.4 UI

- AI 面板新增一个工具入口「人设 / 记忆 skill…」，弹窗内可选择
  persona / memory、从文件安装、删除已安装项、保存到 `agent.json`。
- 不恢复 `test_v034_ai_panel.py` 禁止的旧标签；不把 skill 做成第二个
  AI 面板。

## 3. 验收

- B4：新增 `tests/test_v052_b4_memory_impression.py`，覆盖四档表达、
  ghost、语义去重、否定保留、语义召回、无新增依赖源码守卫。
- B5：新增 `tests/test_v052_b5_skills.py`，覆盖校验、安装 / 覆盖 / 删除、
  选择与默认回退、人设段追加、lore 抑制、蒸馏周期覆盖、无代码执行守卫、
  UI 接线与配置白名单。
- 两批各自跑 `QT_QPA_PLATFORM=offscreen python3 -m pytest -q`，全绿后
  才提交；文档数字按最终实测回填。