# CHANGELOG

按时间倒序。只记会影响观感或数据格式的行为变更；内部重构不列。

## v1.1.0（语音流式与对话优化，2026-12-19）

- **修复长对话后回复变成 `[6 \t\n]` 这类空壳**：本地历史里 assistant 存的是
  纯正文，回传给模型时与「每轮输出 JSON」的要求冲突，多轮之后模型开始退化
  成 `[6]`、`["杂口" \t]`、`[\t]` 这类数组碎片，气泡与记录里的正文就「没了」。
  现在发给模型前会把历史 assistant 统一回包成 `{"text":…,"emotion":…,
  "action":…}`，数组包对象的回复也能正常解析。

- **回复字数改为可配置**：桌宠卡片菜单新增「回复字数…」，默认 30 字、可调
  10–10000 字，按桌宠独立保存（`chat.reply_chars`），换接口不丢；prompt 里的
  「不超过 N 字」与截断提示都跟着这个值走，不再写死 30。

- **修复 emotion / action 被念出来**：模型偶尔回 `[("text":…,"emotion":…)]`
  这类括号错位的假 JSON，严格解析失败后整段原文会被当成正文，气泡和语音里就
  带上 `emotion normal action none`。现在解析失败会先做一次字段抢救，只取
  `text` 正文并恢复 emotion / action / mood_hint，兜底成纯文本的情况也不再
  被截掉尾巴。

- **语音先出声、文字先出**：回复从「整段合成完才播」改成**按句流式**——第一句
  合成完就出声，后面的句子在播放期间由后台线程接着合成，首字音从十几秒降到
  一句的时间；单句上限 60 字，句间可能有轻微换气感。语音模式下回复文字在流式
  返回时就显示，气泡常驻到朗读结束，合成那几秒不再像卡死；预热也按句做，整条
  发言逐句命中缓存。

- **记忆召回补三处缺口**：单聊每轮从只注 1 条摘要改为最多 3 条（第一条总保留，
  其余需相似度达标）；`fuzzy` 记忆被强 cue 追问时回读事件主干、写回当前纪元并
  当轮升回 `exact`，带 `meeting` 的 `ghost` 能回读主干时同样复活；episodes 到
  200 条上限时优先丢最旧 active，为 `active=False` 的 GHOST 指针保留约 1/5 配额，
  不再连指针一起硬删。显式记忆的 50 条上限与 8 条注入上限不变（无 supersede
  语义，不属于 GHOST 指针承诺）。

- **关闭 / 切换桌宠时停朗读**：关窗（包括在宠物空间切换桌宠）会立刻掐断正在
  播放的语音并清掉待显示气泡，不再由旧桌宠把当前这句读完。
- **本地联网检索改为默认开启**：全局 `web_search` 配置就绪（有可用 key）后，
  桌宠不用再逐只打开开关，默认就由模型决定是否搜；想关掉某只仍在「AI →
  联网检索（本地）…」里点一下（写入显式 `false`）。旧版本持久化的全局
  `chat.web_search=false` 视为未设置，升级后立即生效；没配 key 时仍不发
  任何网络请求。
- **说「联网」就真的联网**：单只对话里，用户消息出现「联网 / 上网 / 搜索 /
  查一下 / 天气 / 新闻 / 实时 / 最新消息 / 汇率 / 股价 / 比分 / 现在几点」等
  明确请求（共 26 个词）时，固定走「先搜再喂」：即使这只桌宠的开关没开，
  只要全局 `web_search` 配置就绪，本轮也先检索再答；prompt 会明确
  「已实际检索，不要再回答无法联网」，回答末尾照旧带实际来源。日常闲聊不
  触发，其余回合仍按桌宠自己的「模型自主调用 / 先搜再喂」设置。未配置搜索
  key 时仍按原样离线回答。
- **桌宠偶尔不置顶**：桌宠每 1.2 秒自查一次置顶状态。Windows 上置顶位丢失、或上方
  压着普通窗口时自动 `SetWindowPos(HWND_TOPMOST)` 抬回最上层（不抢焦点，也不跟
  气泡 / 输入框 / 右键菜单抢层级）；Linux（xcb / XWayland）检查
  `_NET_WM_STATE_ABOVE` 是否还在，丢失就补发 EWMH 置顶请求再抬升，不再只靠
  `raise_()`；其余平台仍用不抢焦点的 `raise_()` 兜底。打开设置
  藏起桌宠再恢复时立刻复核一次，不必等定时器。
- **桌宠永久删除入口**：画布右侧竖条在小房子下面新增红色垃圾桶。点开后可勾选界面上
  有问题的桌宠（支持多选），二次确认后永久删除素材、manifest 条目，以及这只桌宠的
  人设 / 故事 / 关系 / 聊天记录 / 每只记忆，**无法找回**，不经过回收箱。
- **人设新增「对主人」**：人设编辑第一个 tab 可自写「你是这只桌宠的谁、你们之间
  的故事或约定」（`owner_identity`，≤600 字，仍写 0600 人设卡）。单聊把它作为
  `[owner]` 段注入，**不受** `persona.enabled` 影响；每轮对话结束都会给「对主人」
  累计 1 点熟悉度与 1 点好感，不再依赖「关系」开关（该开关只决定是否把关系块
  再注入后续 prompt）。自动记忆照旧每轮写回。
- **文字跟随语音进度**：娱乐讨论的回复改成整段合成、连续播放（不再逐句打断
  语音，句尾不会多出换气停顿）；聊天区文字按音频时长逐字打出，像 agent 一样
  流式出现。播放中途停止 / 超时时，最终回执补齐剩余文字并照旧标注状态，整段
  文字仍只出现一次。同时移除「接话音」：语音按席依次播放，生成最多提前半轮
  （正在播放的那条不计入提前量），名额满即阻塞，不会整场先跑完浪费 token；
  状态条区分「准备中」与真正开始播出的「发言中」，不再出现「第 5 次发言」
  但聊天区还停在第一轮。
- **说完直接接上**：当前这条开始出声时，下一条的音频在后台预合成；上一条说完
  即可用缓存直接播，不再先等 TTS 合成。条间默认停顿从 200ms 改为 0（仍可用
  `entertainment.gap_ms` 调大），两人对话听起来是连续的。
- **主持收尾也有声音**：散会时主持人那段收尾总结改走同一条播放线程，最后一条
  出声、文字照样逐字跟随；收尾语音与剩余发言并行预合成，散会不再多等一次 TTS。
  播放中途停止 / 超时仍回退为文本气泡并标注状态。
- **自动记忆蒸馏不再卡顿**：每 N 轮触发的那次额外 LLM 蒸馏改到后台单线程排队，
  不再堵在生成线程里；发言之间的周期性强停顿消失，token 占用不变。
- **散会不再是零记忆**：发言原文随槽位一起入热层，蒸馏 prompt 带上桌宠显示名与
  本人发言；散会时再用 0 次模型调用写一条确定性会议摘要（对方名字 + 各席实际
  说过的话）。短会不足 N 条也能记住「和谁聊了什么」，之后每轮蒸馏推进纪元，
  旧摘要自然从 exact 退回 fuzzy，而不是直接消失或只剩空洞的「互发回应」。
- **印象与下次相遇**：散会除了加心数，还按本场实际发言与态度给每只桌宠写一句
  对同场者的印象（谁顶过嘴、谁接得上话、对方原话是什么），同样 0 次额外模型
  调用，存进关系文件的 `impressions` 字段。下一场娱乐讨论时，每位发言人都会
  收到「上一位说话者」的真实名、心数、口吻与印象；首位发言者则带上所有同场者。
  单聊里的非主人关系块也改用素材 manifest 的 `label`，不再把内部键喂给模型。
- **关系页看得懂对谁（补齐）**：除人设卡外，关系条目还会按素材 manifest 的
  `label` 解析显示名；即使从桌宠窗口打开、只带当前桌宠的 labels，也不会把
  其他桌宠显示成 `custom::…_pet` 原始键。关系条目与记忆徽标同时显示散会留下
  的印象，`owner` 显示为「主人」。
- **召唤即热语音**：召唤桌宠时（已开朗读且有音档）在后台拉起常驻 TTS 子进程并
  加载对应模型，只加载不出声；第一条回话不再先卡一次模型加载。没装好 TTS / 没开
  朗读时不做任何预热。
- **桌宠空间召唤可见**：在桌宠空间里点缩略图召唤时，新桌宠会立刻 `show()` + `raise_()`，
  显示在空间窗口之上；此前因全局锁会马上 `hide()`，看起来像没召唤成功。
- **关系页只读**：长期记忆「关系」页移除「校正心数」「初始化关系」入口与心数下拉框；
  心数 / 熟悉度只能靠对话逐步提升，界面不再写入 `source: user_explicit`。
- **记忆页重置**：新增「重置…」，确认后删除当前桌宠的长期记忆、对话原文、摘要、
  待蒸馏队列、关系 / 好感、蒸馏纪元与聊天记录文件，底层清空且无法找回。
- **好感变化徽标**：对话原文右侧显示每轮好感增量，涨为绿色 `+n`、跌为红色 `-n`，
  不再在正文里单列一行文字。
- **关闭落地回弹后彻底停住**：右键关闭 `落地回弹`（或 `--no-land`）后，松手立即
  清零甩动速度，物理步进直接返回，不再有残余惯性把窗口带偏；开启时行为不变。
- **娱乐讨论默认开启且没有开关**：窗口不再有「启用娱乐讨论」勾选框，打开即可用；
  候选池与「办公桌开会」/桌宠空间共用同一份名单，同一 SKU 的多个形象各占一行
  （此前读的是仓库内旧素材副本，会出现重名的 `custom` 行）。
- **娱乐讨论直接用桌宠空间配置**：选席位时列表直接显示每只桌宠已绑定的
  「接口 / 音色」，确定后即按桌宠空间的 API 与音档发言；席位菜单只保留
  静音 / 音量 / 试听，不再提供「接口 / 模型」「音色…」二次选择（嘉宾仍可选
  本场内置音色）。开始前与重新选席都会重读配置，桌宠空间里刚改的接口 / 密钥
  立即生效。
- **娱乐讨论专属音档匹配**：形象 stem 带 `_pet` 后缀时也会正确匹配桌宠空间里
  已保存的专属音档；此前查找键没做同样的安全化，蜜蜜会显示「无音档」，
  努努斯则静默回落到 SKU 级音档。
- **娱乐讨论失败可见**：接口异常（例如逐桌宠 API key 失效的 401）不再静默跑完；
  聊天区逐席显示「某某 发言失败：原因」，结束行统计失败条数（此前只显示
  「已结束：轮次到顶」，看起来像没开始就结束）。
- **桌宠专属密钥不再被全局钥匙串覆盖**：单只桌宠绑定时保存的 `key_file` 是这份
  配置的专属凭据；此前只要全局开了钥匙串，同名 `key_env` 槽位里的全局 key 会
  优先，把别的服务的 key 发到当前地址（表现为绑定后每轮 401）。现在配置带
  专属 `key_file` 时按「配置专属密钥」读取，不回退全局槽位。
- **娱乐讨论不再继承全局 `json_mode`**：讨论席位固定按纯文本请求
  （`json_mode=off`）；此前全局开了 JSON 模式时，部分服务（如阿里云 MaaS）
  会因提示词不含 json 直接返回 400，整局都是失败行。
- **退出不再被弹窗锁住**：人设 / 记忆 skill、多模型路由从小窗 `exec()` 改为非模态
  `show()`，打开时主窗口右上角 X 仍可关闭；新增应用级 `Ctrl+Q` 作为随时退出的兜底。
- **默认开启**：自动记忆（`memory_autowrite.enabled`）与两个内置 skill
  （`skills.persona=persona_form`、`skills.memory=memory_default`）改为缺省即生效；
  显式写 `false` / 空串仍按用户选择关闭。

## v0.5.2（记忆印象层与 skill，2026-12-05，本地未推送）

- **记忆印象层（B4）**：
  - 信任表达四档改为代码查表（`source: code`），由记忆条目的活跃度 / 来源决定口吻；
    不新增第二层情绪状态机，仍只输出一行 `[recall]`。
  - 新增 GHOST 档：能读到 `inactive` / `superseded` 条目，表达「曾存在过但说不清」；
    只给标签与 gist，不泄露被取代的原文、人名、日期或型号。
  - 语义去重改为本地归一化：多字近义词词表 + 字符二元组 Jaccard（`similarity`
    取原始与归一后的较大值），**不是嵌入模型**，不新增依赖。
  - episodes 语义召回接入 prompt；无 active 命中且不是记忆问句时不输出 `[recall]`；
    精确档详情最多 3 条、每条 ≤80 字。
- **人设 / 记忆 skill（B5）**：
  - 新增声明式 JSON skill：`spec=desktop_pet_skill`、`spec_version=1.0`，
    仅 `persona` / `memory` 两类；字段与参数键封闭，安装后 0600 落盘，**不执行代码**。
  - 内置 `persona_form`（抑制故事层）、`persona_full`、`memory_default`、
    `memory_every_turn`（把蒸馏间隔设为 1，仅在选中时生效）。
  - AI 面板新增「人设 / 记忆 skill…」：选择、从文件安装、删除；
    选择写入 `agent.json` 的 `skills.persona` / `skills.memory`。
  - 默认空选择时，prompt 与记忆节奏和 v0.5.0 完全一致；`skills` 已加入配置白名单。

## v0.5.1（记忆蒸馏与关系层优化，2026-12-01）

- **关系进度条**：新增 `affinity ∈ [0,99]`，新 pair 一律 `2 心 / 50`；单次事件
  ±50 封顶，跨 100 升心、低于 0 降心，5 心 / 0 心不溢出；默认只改受影响方单向；
  每对每场每类信号最多 1 次（冷却位随文件持久化）。旧关系文件缺 `affinity` 按 50 补齐。
- **取消时间衰减**：删除 `relation_store.apply_decay`，好感不再按墙钟回落；
  `relation` 只在信号命中的事件轮写入，无 target / 寒暄轮内容与 mtime 均不变。
  `test_revive_and_decay_floor` 重写为 `test_no_time_decay_and_revive`，1 换 1。
- **四动作契约**：`append_turn`（每轮 0 调用写 `.hot/<meeting>.jsonl` 结构化槽位）、
  `apply_affinity_delta`（0 调用写关系格子）、`distill`（累计 N 条新槽位才 1 次调用，
  按 sku 各出一份 gist，游标防重复）、`recall`（0 调用，只注入一行 `[recall]`）。
  会议散场不再每轮写 `.raw`；冷层只在蒸馏点写一次，不硬删 `.raw`。
- **tier 与 `[recall]`**：按蒸馏轮次推进 `memory/<scope>.tier` 纪元（不用墙钟）；
  条目记录 `epoch`，刚蒸馏的为 `exact`、旧条目转 `fuzzy`；`user_explicit` 骨架免疫模糊；
  `[recall]` 为一行纯值 + 一句 gist，与 `[tone]` 同属 `source: code`，全文无「请演得像记不清」。
- **系统钥匙串写入 / 删除 / 迁移**：`chat.keyring=true` 时可在 AI 面板「模型接口」
  勾选「同时写入系统钥匙串」；新增「迁移已存密钥到钥匙串」（只认 0600 文件、
  默认保留源文件）与「删除钥匙串密钥」。未安装 keyring 或写入失败时状态行明示
  原因并回退本地 0600 文件，不新增依赖。
- **多模型路由完整收口**：AI 面板新增「多模型路由…」弹窗，可分别配置
  `chat / vision / reasoning` 的 profile 与 model，留空回退；AI 标注可选
  「快模型出视觉候选 → 推理模型整理同一 schema 草案」，失败时保留视觉候选
  并在报告里写明原因；新增按任务回执（实际 provider / model / 来源）。
  `routing.enabled` 仍默认关，未配置时行为与旧链路一致。

## v0.5.0（人设两层 / 记忆写回 / 关系矩阵，2026-12-01）

- 新增**三块默认关、彼此独立**的能力：`persona_v5.enabled`（性格形式层 +
  故事层按需注入）、`memory_autowrite.enabled`（每轮记原文、每 N 轮蒸馏）、
  `relation.enabled`（双向 0–5 心关系）。全关时 prompt 与 v0.4.0 逐字一致。
- 人设卡支持 `<sku>__<stem>.json` 形象级文件，旧 `<sku>.json` 只作兜底；
  新增 2–3 层 `layers`（触发 / 表达 / 击穿条件），击穿条件含身世、童年、
  遭遇等事件词整张卡作废。人设编辑新增「性格形式层 / 故事层」两个 tab。
- 新增故事层 `lore`：条目带 1–8 个触发词、`min_hearts` / `min_familiarity`
  双门槛；只扫当前输入，最多注入 3 条，只给 `fact` + `sayable`，
  `unsayable` 永不进 prompt，未命中不产生 `[lore]` 段。
- 新增记忆写回管道：`.raw` 每轮 0 调用追加，每 `distill_every`（默认 5）
  轮蒸馏；结果先入 `pending`，失败下轮补写；0.92 字符二元组去重；
  同主题新事实 `supersede` 旧条但保留旧版本；`inferred` 标 `unverified`，
  不参与召回 / 人格 / 关系；owner / pet / meeting 三类物理隔离。
- 新增关系矩阵：心数 `0..5`、`source: code`，新形象对 owner 与所有已有形象
  双侧各置 2；冲突只读 `_stance` + 可观察措辞，单场每对最多 −1、带冷却、
  不越级、不低于 0；正常沟通熟悉度 +1 并解锁对方故事（只「知道」，不进
  prompt）；连续 3 轮无冲突回升 +1；衰减下限 1。双向严格 0 才触发互揭短，
  只用已解锁 `sayable`，不碰 `unsayable`、不编新身世、不扩散到 owner。
- 请求分段固定为 `[persona] → [relation] → [tone] → [lore] → 当前输入`；
  六档口吻只调形式，0 心答 `2+3` 仍是 `5`。
- 记忆治理窗口新增只读「关系」页：双向矩阵、来源标记、`inferred` 灰显；
  手动校正写 `source: user_explicit`。娱乐席位右键新增「对 TA 的态度（只读）」
  与「调解 +1 心」；历史 Markdown 导出新增关系附录（不导出 episodes 原文）。
- 三个开关默认关；保护 7 项与 `arbiter.py` 零 diff；蒸馏复用已启用
  `chat_provider`，不新增 host / key / 网络面。
- 记忆治理窗口汇总「记住…」条目与 episodes（对话 / 群聊 / 对某只），
  可新增、编辑、删除、清空；顶部新增 `人设两层` / `自动记忆`（含蒸馏间隔）
  / `关系` 三个开关并写回 `agent.json`；关系页可初始化「对主人 2 心」并按
  目标手动校正。`remember` 统一由 `ChatWorker` 落盘，编辑器 AI 面板与桌宠
  对话都会写入；`list_skus` 不再把 episodes 文件误认成桌宠键。

## v0.4.0（娱乐语音 / 记忆治理 / 联网检索，2026-12-01）

- 新增**娱乐讨论（语音）房间**（默认关）：5 个场景（1/2/3/6/12 席）、
  微信式聊天（圆形头像）、嘉宾补位。音档与接口改为按**形象（SKU + stem）**
  保存，旧 `<sku>.json` 继续兜底；同 SKU 的多只形象可各用不同音色 / API。
- 语音改为**按句合成 + 本地缓存**：逐句切分、逐句播放，缓存到
  `~/.local/share/desktop_pet/tts_cache/`（默认保留 400 段），
  可用 `DESKTOP_PET_TTS_CACHE` 改位置。
- 克隆参考音频保存前做**本地预处理**：转单声道、裁首尾静音、去直流、
  峰值归一、24k、限制 2–30 秒；非 WAV 在装有 `ffmpeg` 时自动转换。
  克隆真人声音必须勾选授权确认，写入 `reference_consent`；参考文本可用
  本机 ASR（`voice.asr`）一键转写。
- 席位头像菜单支持**静音 / 音量 ±10% / 单独试听**；静音席只显示文本、
  不占播放门禁。嘉宾可在本场选 9 个内置音色之一（不写盘）。
- 「讨论到底」轮数可配：`entertainment.until_rounds`（1–50，默认 8）。
- 历史支持**导出 Markdown** 与**从下一轮继续**；续跑恢复场景/席位/音色，
  旧轮次合并保存，历史上限同步到 50 轮。
- 新增**应用侧联网检索**（默认关）：`agent.json` 增加全局 `web_search`
  配置（目前实现博查，`key_env` 默认 `BOCHA_API_KEY`，也可用 `key_file`），
  单只桌宠用 `chat.web_search` 打开，会议用底部「联网」勾选。开启后先本地
  搜一次（默认 5 条，300 秒内同一问题复用缓存），把标题 / 摘要 / URL /
  日期拼进 prompt，任何接口都能共用；会议由主持人拆 1~3 条检索词并行搜
  （按 URL 去重；少于 10 条就换关键词继续补搜，最多 20 轮），全桌共享同一份，
  不会每只各搜。检索失败只注入「没获取到资料」，不中断对话、不编数字。
  与 `chat.search`（服务端字段）互不影响。
- 联网默认改为**「模型自主调用」**（Trae 同款）：桌宠空间 AI 菜单「联网模式…」
  可逐只切回「先搜再喂」。该模式下先发一次带 `web_search` 工具的请求，模型
  自己决定要不要搜；单轮最多 20 次，一轮里的多个查询并行执行，资料不足时
  会换关键词补搜，拿到结果后追加 `role=tool` 消息再流式作答。回答正文没带
  链接时，自动把本次实际检索到的来源（最多 5 条）附在末尾，不依赖模型自觉。
  模型判断不需要搜时直接用这一轮的正文，不再多花一次请求；接口不支持 tools
  （400 / 报错）时自动退回先搜再喂，不中断对话。
- AI 助手面板新增**「联网搜索（可选）」**配置区，和对话模型同一套写法：
  请求地址 / 环境变量名 / API Key（存本地 0600）/ 条数 + 「保存搜索配置」
  「测试搜索」。保存写 `agent.json` 的 `web_search`，key 只落在
  `~/.config/desktop_pet/keys/web_search.key`；测试会真的搜一次并回报条数。
- 桌宠空间 AI 菜单区分两条入口：原来的「联网搜索…」改名为
  **「服务端联网…」**（1-token 探测后用服务端字段）；新增
  **「联网检索（本地）…」** 直接开关应用侧检索，未配置 key 时提示怎么填。
- 阿里云百炼工作空间端点（`*.maas.aliyuncs.com`）加入「可关思考」名单：
  `chat.thinking=false` 时发 `thinking:{type:disabled}`，推理模型不会再
  把 512 token 全用在 `reasoning_content` 上、正文为空。
- 办公桌开会新增**「联网」勾选**（默认关）：勾上后只给腾讯 TokenHub 写
  `web_search_options.enable`（LongCat 的 Chat API 没有搜索参数、阿里云
  deepseek 不接受，都会自动跳过并在状态栏标出），不硬塞字段、不制造 400。
  注意：TokenHub 还需在控制台「开通管理 → 插件」开通联网搜索，否则字段被
  接受但不会真的搜（响应里没有 `search_results`，用量里没有 `web_search_call`）。
- 讨论提示词新增实时信息规则：天气、新闻、股价这类会变化的内容，有搜索结果
  就只依据结果，没有来源就直接说不知道，不要给具体数值或编造引用——这条不
  依赖联网开关，始终生效。

- 办公桌开会新增**「资料…」**：选一个本地文本类文件或 `.docx`，抽出正文附在
  问题后发给参会桌宠。只读、不落盘、不缓存，最多 6000 字（超出截断并标出
  原文总字数）；「清除」后立即失效。PDF 与旧版 `.doc` 明确报不支持；正文会
  随提问进入已配置的模型接口。

- AI 面板「AI 功能」只保留**「办公桌开会…」**，其余入口（模型接口 / 生成参数 /
  标注报告 / 用量统计 / 密钥来源 / 聊天记录 / 多 Agent 扇出 / 多 Agent 讨论 /
  表情中间帧 / 开会评审 / 云办公状态）从面板移除。右键菜单里的聊天记录、
  长期记忆、用量统计、密钥来源、云办公收件箱不受影响；对应后端模块全部保留。

- AI 开关去掉三个没有配置入口的占位：**多模型路由 / 系统钥匙串 / 语音**。
  三者都依赖手改 `agent.json` 才有实际行为（路由缺任务配置 UI、钥匙串只有
  读没有写、语音没有 TTS/ASR 命令配置入口），留在界面上点了也不生效。
  配置键 `routing.enabled` / `chat.keyring` / `voice.enabled` 保留，手改
  仍按原逻辑生效。

- 对话不再直接启动外部程序：`launch:*` 动作默认从对话词表里剔除。此前
  模型看到「打开计算器」会把 `launch:calculator` 当回答的动作填进去，
  而这条动作 `confirm=false`，聊天时会被直接拉起。需要模型代开程序时
  显式设 `chat.allow_launch=true`；右键菜单 / 双击手势的绑定不受影响。

- 修复聊天记录不落盘：`_save_turn` 里写了包内相对导入，而 `launch.py`
  是平铺导入运行的，落盘前抛 `ImportError`，导致最终气泡不发出、记录也
  写不进去（用量却已经记了一笔）。改为只用文件顶部的双路导入。
- 流式气泡改为从头显示：此前只取尾部 60 字，长回复会不断顶掉前面的
  文字、看起来像「快速跳过」。现在从第一个字开始显示，上限仍是
  `chat.bubble_chars`，气泡随内容向上长。该上限默认从 120 提到 **240**
  （约 11 行），需要更长可填到 400。
- 气泡尺寸跟随文字：宽度按最长一行定（48–320px，单个「？」不再被
  120px 下限撑成大框），长数字 / 链接按**可用宽度**插零宽断点，行内
  填满而不是留下大片空白；高度每次都用字体度量重算（此前用了
  `heightForWidth`，它会沿用上一次固定尺寸的缓存，长回复之后再说短句，
  框缩不回去）。
- 修复所有头顶气泡看不见：气泡是顶层透明 QLabel，QSS 背景在透明窗口里
  不落像素，深色桌面上只剩几乎看不见的深色文字。改为自绘圆角白底
  （`_BubbleLabel`），边框、圆角与字号保持原样。
- 全局默认 `chat.max_tokens` 从 120 提到 **512**：120 对 JSON 回复余量太小，
  推理型模型更是一段思考就吃满。已保存的 `agent.json` 不会被改写，需要的话
  在「AI → 限制 Token…」里自行调整。
- 修复 hy4（腾讯 TokenHub）等推理模型「接不上」：这类模型先整段输出
  `reasoning_content`，`max_tokens` 被推理吃满后正文为空，界面看起来像
  连接失败。现在对 `tokenhub.tencentmaas.com` 按 `chat.thinking=false`
  发送 `thinking:{type:disabled}`；万一仍只收到推理，也会明确提示「正文被
  token 上限截断」，不再静默返回空回复。
- 桌宠右键移除「表情别名表…」：只读诊断表没有日常使用场景。别名模块
  `expr_alias.py` 与运行时归一不变，模型说 `happy` 仍落到 `joy`。
- 长期记忆治理：桌宠空间卡片「AI → 记忆…」与桌宠右键「长期记忆…」可查看、
  编辑、删除或清空当前桌宠的记忆。只操作 `~/.config/desktop_pet/memory/`
  里同一份 0600 文件（原子写、按 `<sku>--<stem>` 隔离），不新增状态源，
  不碰 manifest / arbiter；写入仍只由「记住…」或治理窗口的显式操作触发。
- 聊天记录 / 记忆窗口的桌宠下拉改为显示**人设里改过的名字**（manifest
  `label`），不再显示 `sku / stem` 长串；落盘键不变，读不到名字时仍回退
  到原来的 `sku / stem`。
- 聊天记录 / 记忆窗口的桌宠列表改为按 `<sku>--<stem>` 生成，不再只显示 SKU；
  此前列表里只有一个 `custom`，按桌宠打开时对不上实际文件、看起来是空的。
  旧版未分桌宠的 `custom.json` 仍作为独立记录保留，新记录按桌宠分开。
- 长回复气泡：气泡改成独立置顶小窗，自动换行、按内容加宽（上限 320px）、
  夹在屏幕内，不再被桌宠窗口裁掉；新增 `chat.bubble_chars`（默认 240，
  10–400）控制显示字数上限，完整正文仍进聊天记录。
- 气泡停留时间：`chat.bubble_hold_ms` 为 0 时按字数自动计算（3–12 秒），
  也可填固定毫秒数；长回复不会再 6 秒就消失。
- 联网搜索：开启时不再发送 `response_format: json_object`（部分中转会忽略
  或直接拒绝该组合），并放宽解析——代码块 / 前后带引用的 JSON 能提取，
  纯文本回答按中性表情显示，不再报「回复不是合法 JSON」。
- AI 表情接上运行时：对话的 `emotion` / `mood_hint`（`joy / sleepy / angry /
  sad / shy`）继续走封闭覆盖层键，缺对应覆盖层 PNG 时自动降级到基态
  （`joy/shy→smile`、`sleepy/sad→half`、`angry→surprise`）再交给
  `ExprBank`，不再因为「未知键 = 原样返回」而完全没有视觉变化；降级表
  `OVERLAY_FALLBACK` 只出现在 `ai_expression.py`，AI 可选项仍是封闭白名单。
- 眨眼时间轴新增**「半眼」**勾选列（写进 manifest 的 `half`，与
  `blinks_from_plan` / `anim.py` 已有字段对齐）：勾上后这只眼在那拍只闭
  一半，保存 / 恢复都能往返；此前 `half` 只能靠手改 manifest。
- 没有眼眶 mask 的素材不再把「表情」菜单整项置灰：保留禁用提示，另给
  可点的「如何启用表情…」说明（去眼睛面板标眼眶 → 重新生成素材）。
- 开会「讨论到底」的收敛判定修复：表态识别改为按句切分，先写几行核对、
  再单独一句「**同意。**」也能认出。旧逻辑只看开头 100 个实义字符，用户
  实测三行核对后表态落在第 158 字，导致第 2 轮三人已经一致却一路聊到第 8
  轮、后几轮开始复述。正文长句里的「我不同意……」仍按原窗口规则判断，
  不会把顺带提到的「同意」误当成结论。
- 服务端联网搜索开关：`chat.search` 默认 `false`；设为 `true` 时向
  `/chat/completions` 发 `enable_search: true`，也可用
  `{"field": "...", "value": ...}` 或 `profiles.<provider>.search`
  换成服务方要求的字段。单只桌宠和会议角色可各自覆盖；不支持该字段的
  服务会直接报错，关掉即恢复，不做自动重试或静默改参。
- 桌宠空间卡片右上角「AI」菜单新增「联网搜索…」：未开启时先用一条
  `max_tokens=1` 的极短请求探测当前接口，拿到首包立即断开；接口接受
  搜索字段才写入这只桌宠的配置，不支持则弹提示并保持关闭。已开启时
  再点即关（写显式 `false`，可覆盖全局开关）。探测会临时关闭
  `json_mode`，避免服务端因 `response_format=json_object` 要求消息里
  出现 `json` 而误报 400。
- 开启联网搜索后，部分服务会忽略 `response_format`，直接返回「说明 +
  代码块 / 引用链接」的普通文本，导致原来整段 JSON 解析失败、气泡报
  「回复不是合法 JSON」。现在先从代码块或前后说明里提取 JSON；仍解析
  不出时，搜索模式下把正文按中性表情显示，不再误报连接失败。
- 「说句话」不再用系统原生输入框，改成贴着桌宠弹出的圆角小卡片：
  多行输入、Enter 发送 / Shift+Enter 换行、200 字计数与超长禁用、
  Esc 关闭；发送中再点会提示「等我回完这句…」。输入框是非模态独立
  窗口，拖动标题区可移动，打开时桌宠保持显示、不被一起藏掉。

- 新增按 SKU 的**只读人设卡**：`~/.config/desktop_pet/persona/<sku>.json`
  （模板 `desktop_pet/persona.example.json`）。程序只加载、不提供写入接口，
  字段是封闭白名单（`spec` / `spec_version` / `sku` / `name` /
  `contradiction` / `answer_shape` / `never_says` /
  `interaction_examples` / `style_metrics` / `voice_preset`），多一个键
  （含旧版 `sample_lines` / `forbidden`）整张卡作废；
  新增独立开关 `persona.enabled`（默认 `false`，与对话 / 生成 / Agent
  三个开关互不影响），开启后拼进 system prompt 的人设段，作用于对话、
  `ask_pet` 与开会各方；缺文件 / 坏 JSON / 未知字段 / 路径越界都回默认
  口吻，不抛、不联网、不写盘。人设卡只影响口吻，不进入收敛判定。
- 人设写法按「减，不是加」：用一条矛盾 + 带 `user` 行的互动范例代替
  「傲娇 / 毒舌 / 精明」这类形容词标签，不写身世经历；`answer_shape`
  用正向陈述描述输出形态。`never_says` 不再拼进 prompt（避免点名激活），
  改为回复生成后由代码删掉命中的分句；卡片里若出现「题面 / 系统标注 /
  按要求 / 直接采用 / 以它为准」等任务框架字样，整张卡作废。
- 运行时段压到几行：`[persona]` + 一句回答形态 + 一句口吻 + 最多 3 条
  `U:/A:` 范例 + 风格限制；开会与 `ask_pet` 用轻人设（范例最多 2 条、
  整段更短），只留「结论 + 必要依据」。人设蒸馏的长提示词属于配置期
  材料，落在 `docs/persona_optimize_prompt.md`，不进运行时、不进每轮
  请求——常驻长提示词会白花 token 并诱发元话语。
- 开会改为实时显示：每只桌宠一说完就立刻出现在右侧对话区，不再等整场
  结束才一次性铺开；第 2 轮起在发言前标出轮次，停止时已说出的内容保留。
- 开会新增主持人：默认第一只添加的桌宠当主持人，坐桌子正中（金色描边 +
  「主」徽标），上方「主持人」下拉可更换；讨论结束后由主持人用一句话
  收尾总结，总结用量单独记在 `meeting_host` 类别（主持人名下）。
- 开会新增「讨论到底」：最多 8 轮，从第 2 轮起要求各方同意或指出分歧并
  反驳；每轮结束把本轮发言单独存成 round 切片，只对这个切片做收敛确认
  （不少于两条非空回答，且全员明确「同意」或两两相似度达标；任一方
  「不同意」不算），确认为真立即停止并丢弃剩余发言，主持人总结也只依据
  这一轮切片；全员同意但措辞不同时不再误报「分歧」。
- 开会补上「当前时间」：每位参与者的 prompt 和主持人总结都以**纯值**
  注入本地时间（含星期），不再附带「以它为准 / 不要自己推算」这类任务
  框架字样——角色会把这些字样当台词复述（「系统标注为…，直接采用即可」）。
  此前只有单只桌宠的对话注入了时间，开会里问「今天星期几」时三方各自
  编造日期（如 2025-06-18 / 2026-06-17），现在不会了。单只对话的
  system prompt 同步改为纯值注入。
- 收敛判定补上「第一句结论一致」：第一轮三人说法各不相同但结论相同
  （如「2」「2。」「我认为1+1等于2。」）时当场收敛，不再白跑第二轮；
  短数字结论允许被更长的说法包含，「同意，结论：2+3=5」「答案是 5——…」
  这类前缀会逐层剥掉、破折号 / 逗号后面的解释不参与比较，句式相同但结论
  不同的仍判为分歧。问题在要一个数时（多少岁 / 2+3=？）再比第一句末尾的
  数值答案：中文数字与阿拉伯数字等价（四岁 = 4 岁），单位不同（5 天 / 5 周）
  或数字后挂着整句解释（「3 天不够」）不算一致。第一轮提示词同步要求
  「第一句直接给结论」。末轮只剩措辞差异时也不再误报「分歧」，共识取
  最短的那句。
- 表态判定窗口放宽：模型先写「核对：…」再补「同意」时也能认出同意
  （此前只截开头 12 字，会漏判并多跑一轮）；被停止的那一轮没走完，
  不再拿残缺切片报「分歧」，也不展示「末轮共识」。
- 开会讨论的提示词改为「先核对再表态」：把「其他人观点 + 自己上一轮的
  观点」一起给出，要求先核对事实与理由，只有实质性分歧才反驳，不要为了
  显得独立而制造分歧；系统提示也同步改成核对后再决定同意/不同意。
- 修复停止时的报错：取消会从别的线程关闭响应，底层读取抛出的
  `'NoneType' object has no attribute 'peek'` 现在统一显示为「已取消」。
- 严格停止：运行中「停止」立即关闭当前响应，剩余发言与主持人总结都不再
  发起；关闭窗口会取消线程、等待退出并兜底终止，停手后零请求、零 token。
- 开会新增历史 / 继续 / 删除：每次讨论结束（含停止）自动写一条
  `~/.config/desktop_pet/meeting_history.json`（0600、最多 50 条，只存
  问题、参与桌宠名字 / SKU / stem、各轮发言与主持人总结，不存 key / URL）。
  「历史记录…」可载入查看、恢复参会并「继续」在原对话上讨论：接着上一轮
  切片，从被打断的那只桌宠继续，已说过的不再重复；上一轮完整走完才开新
  一轮。主持人只依据最新一轮切片收尾。「删除对话」删除当前对话与本机记录，
  历史窗口也支持逐条删除。
- 单次回复 token 上限可调：桌宠空间「AI → 限制 Token…」按单只桌宠写到
  `skus[<sku>].pets[<stem>].chat.max_tokens`，没设过沿用全局
  `chat.max_tokens`，换接口不重置；开会窗口底部也新增「Token 上限」。
  两处都用「常用档位（512 ~ 32768，默认 1024）+ 自定义任意正整数」，
  显式值优先于讨论保底 1024。
- 修复：打开设置 / 模态窗会临时隐藏桌宠，全部隐藏时 `PetPack` 定时器停掉，
  关闭后没有重启，导致桌宠不再动、表情差分也不再切换；现在恢复可见会重新
  拉起定时器，隐藏的窗口也不再被踢出名单。

- 对话入口补齐：桌宠空间卡片「和它说话…」、桌宠右键「AI 对话…」、
  编辑器 AI 图标仍是完整面板入口；桌宠本体不再放悬浮按钮。
- 桌宠右键菜单精简：移除「放大 / 缩小 / 恢复初始大小 / 复位到右下角」
  与「退出桌宠系统」；缩放仍可用滚轮。
- 窗口可调节：主窗加最小尺寸并适配小屏；设置页改为可滚动、可缩放；模型接口、
  AI 助手、动作设置、新建 SKU、能力补全向导、桌宠空间都加最小尺寸或缩放柄。
- 桌宠本体仍是透明固定尺寸窗口，不参与工具窗口缩放。
- 编辑器左上 AI 图标改为统一「AI 助手」面板：对话、对话模型、模型接口、
  AI 开关与工具入口集中在一处。
- 对话复用 `ChatWorker` / `stream_chat`；`chat.enabled` 默认关，关时不创建
  worker、零网络。对话模型只写 `base_url` / `model` / `key_env` / profile，
  不写 key。
- 面板内开关覆盖对话、多模型路由、用量记录、系统钥匙串、本地 Agent、
  多 Agent 配置期、云办公、语音；写入 `agent.json` 为原子 0600，保留未知字段。
- 补齐入口：用量统计、密钥来源、开会评审状态、云办公状态；开会评审的实际
  按钮仍在 AI 标注报告弹窗内。
- 模型连接配置可选：在「模型接口」或对话面板「保存为配置…」，之后在对话
  的「已保存配置」下拉里直接选；存储 `model_profiles.json`（0600），只存
  地址 / 模型 / 环境变量名 / profile，不存 key。
- 对话 key 兜底：`key_env` 与 `ai_motion.json` 一致时，环境变量缺失会复用
  模型接口保存的本地 key；不一致不跨用。
- LongCat 兼容：`thinking=false` 且地址为 `api.longcat.chat` 时自动发送
  `thinking:{type:disabled}`，避免推理内容占满 `max_tokens`、正文为空。
- 桌宠空间「改名」改为「人设」：弹窗同时改名字和人设；名字仍只写 `manifest.json`
  的 `label`，人设按 SKU 写 `agent.json` 的 `skus[<sku>]`（`name` / `persona`），
  同一 SKU 共用；桌宠发送对话前会重读配置，改完无需重启。
- 桌宠空间文案：卡片行内按钮与弹窗统一叫「人设」，右上角入口保留「AI」。
- 人设、接口绑定、聊天记录、记忆全部按「SKU + stem」拆到每一只桌宠：
  人设 / 绑定写在 `agent.json` 的 `skus[<sku>].pets[<stem>]`，
  历史与记忆写成 `<sku>--<stem>.json`；同 SKU 的其它桌宠不再串用，
  旧 SKU 级配置仍作为该 SKU 的默认值回落。
- 「AI 生成参数 → 模型接口」补齐配置管理：新增「删除配置」；选中配置时
  地址 / 模型 / 密钥环境变量名一起生效（此前 `key_env` 只保存不应用）。
- 已保存配置支持「每配置一份 0600 密钥文件」：界面可填 API Key，写到
  `~/.config/desktop_pet/keys/<配置名>.key`，配置只记 `key_file` 路径；
  删除配置会一并删除密钥文件。任意多个模型可各用各的 key，配置仍无 key 明文。
- 对话失败不再静默：桌宠气泡与 AI 助手面板显示 HTTP 状态 / 服务端原因 /
  网络错误，便于区分 key、模型 ID 和地址问题。
- 新增「办公桌开会」界面：左侧办公桌场景（桌宠围桌、发言高亮、真实桌宠
  头像），右侧提问与讨论记录，可选 1~3 轮；讨论关闭 JSON 模式，
  避免模型把回答包成 `{"result": ...}`。只读，不写盘、不自动执行。
- 开会改为「添加桌宠」：从「＋ 添加桌宠」邀请 1~4 只，名牌第一行桌宠名字、
  第二行它自己使用的 API 接口名；每只保持自己的人设并用自己的接口发言。
  只有单独接入 API（有地址、模型且能解析密钥）的桌宠可被添加，其余默认
  未接入、不出现在添加入口。
- 新增聊天记录：每轮问答落到
  `~/.config/desktop_pet/chat_history/<sku>--<stem>.json`
  （0600，只存问答正文与时间，最多最近 200 轮）；AI 助手面板「聊天记录…」
  与桌宠右键「聊天记录…」打开只读窗口，按桌宠查看或清空。
- AI 对话优先级：请求中 / 聊天气泡展示 / 说话期间，随机小对话（idle bubble）
  与动作反馈气泡一律让路，不再出现顶掉对话的情况。
- 修复对话日期不对：system prompt 以纯值注入本地「当前时间（含星期）」；
  此前模型只能按训练数据瞎猜。聊天记录时间戳本来就是本地时间，不受影响。
- MCP 对接 Trae：`--mcp-stdio` 改为标准 MCP 兼容（`initialize` /
  `notifications/initialized` / `ping` / 标准 `tools/list` 的 `inputSchema` /
  `tools/call` 的 `content` 包装），保留旧 `notify`；项目根新增
  `.trae/mcp.json` 示例。
- Trae 可以提问：新增 MCP 工具 `ask_pet`，用桌宠当前 SKU 人设和对话模型
  回答，回答写进聊天记录并冒气泡。默认关闭，需 `agent.json` 同时设置
  `chat.enabled=true` 与 `mcp.allow_ask=true`；超时默认 60 秒。
- 桌宠空间每张卡片右上角新增「AI」按钮：菜单里可直接选已保存的接口 /
  模型（只改对话字段，SKU 与人设保留）、改名、查看该 SKU 的聊天记录；
  批量删除模式下隐藏，避免误点。
- 卡片「人设」按钮改回「改名」；聊天记录窗口支持勾选删除部分轮次
  （`delete_turns()`），删空时自动移除该 SKU 的历史文件。
- 换对话模型只更新 `chat.base_url/model/key_env` 与 `provider`，
  不再碰 `skus` / 人设 / profiles。
- 按 SKU 绑接口：卡片右上角「AI → 接口 / 模型」现在只写
  `skus[<sku>].chat`，同一 SKU 的桌宠共用；其它 SKU、人设、全局 `chat`
  不变。菜单多一项「跟随全局」可解除；`stream_chat` 按 `sku` 自动取覆盖。
- 多 Agent 扇出：AI 面板新增「多 Agent 扇出…」，用同一问题问 2~3 个
  Agent（优先开会角色，否则已保存配置），只读展示报告与冲突，不写盘。
- 表情中间帧：AI 面板新增「表情中间帧…」，选两张同尺寸 PNG 插值 2~8 帧，
  按 `hold_ms` 写入 `items[].expr_frames`，统一走 `commit_changes()`。
- 中间帧增强：生成前预览插值中点；超过单帧字节预算直接拒绝；已登记的
  中间帧可一键删除登记（PNG 留在目录，运行时不再播放）。
- 扇出增强：Agent 可勾选、逐个显示进度、可取消；用量写入
  `multi_agent` 类别。`ask_pet` 也计入 `chat` 用量。
- AI 面板新增「高级参数」：失败重试、请求超时、本地 Agent 步数与命令。
- 聊天记录新增关键词过滤与导出（txt / md）。
- `smile_geometry` 覆盖层兜底：没有 joy 覆盖层时用于 joy 表情，
  配置期微笑几何不再是死数据。
- 修复 AI 说话表情双嘴：AI 表情覆盖层默认只叠加眼睑 / 腮红 / 眉毛，不再画
  嘴角弧；素材本身可能是张嘴，再叠弧会出现「双嘴 + 白牙」。需要补弧时在
  manifest 素材项显式写 `draw_mouth: true` 且没有 `mouth_dir`。已重新生成
  本地 `demo_pet_anime3_pet_*` 覆盖层（素材目录不入库）。

## v0.3.3（R3 剩余收尾，未打 tag）

### 行为变更

- 视觉路由调用点：AI 标注报告在 `routing.enabled=true` 且
  `routing.tasks.vision.model` 非空时，只把 `ai_motion.json` 的 model
  换成该值；base_url / key 仍来自 `ai_motion.json`，不新增 host。
- 推理路由调用点：开会角色可写 `"task": "reasoning"`，透传给
  `stream_chat(task=...)`；无效值回退 `chat`。
- 用量面板：`chat.usage_log=true` 时把类别累计原子写入
  `~/.config/desktop_pet/usage.json`（0600）；桌宠右键「用量统计…」
  读取展示。只存类别与估算，不含正文 / URL / key / 原图名。
- 密钥来源检查：桌宠右键「密钥来源…」显示环境变量 / 钥匙串 / 0600 文件
  的可用性与当前来源；只读，不显示 key 内容，不写配置。

### 保护与依赖

- 零新 Python 依赖；不改 schema / manifest / `_render_rgba` / `self.base`。
- 保护 7 项自 `3c6e6d5` 零 diff；skip 仍 1 个模块。
- 本批未打新 tag，按 R3 剩余收尾处理。

## v0.3.2（配置期多角色评审 / 开会）

### 行为变更

- 新增用户层 `~/.config/desktop_pet/meeting.json`（默认关）：配置至少两个
  角色后，标注报告弹窗出现「多角色开会评审」；角色按顺序看「方案 + 前面
  意见摘要」给 `agree / reject`，固定「反方」角色强制参与。
- 全票 `agree` 只标 `ready_for_human_review`；保存仍由人点确认，走
  `annotation_draft.save_draft()` 唯一写盘路径。任一 `reject` / 超时 /
  轮次到顶 → `conflict`，不自动保存。
- 每角色可绑自己的 `profile` / `chat` 覆盖，实现一桌宠一个 provider；
  只改本次请求的内存副本，不翻转全局 `chat.enabled`，不写 manifest item。
- 桌宠头顶新增 token 浮层：TTFT + 前 5s 估算 + 全程累计，只显数字与
  「估算」，不露 URL / key / 原图名；不改 `_render_rgba` / `self.base`。
- 示例 `desktop_pet/meeting.json.example` 默认关、零具体模型 ID / host、
  `key_env` 留空。

### 保护与依赖

- 零新 Python 依赖；`meeting.py` Qt-free，`meeting_worker.py` 只是 QThread 壳。
- 保护 7 项自 `44968f5` 零 diff；skip 仍 1 个模块。
- 对外措辞：`fake provider 端到端（不连真实 API / 权重）`。

## v0.3.1（R3 工程增强 + 未接线补完）

### 行为变更

- 多模型路由：新增 `model_router.py`，按 `routing.tasks.<chat|vision|reasoning>`
  选 profile / model；默认关，空值回退顶层 provider / `chat.model`，
  不内置模型 ID、host。
- 失败重试：`chat.retry` 默认 0（只跑一次），上限 2 次；已吐字不再重试，
  保持「不重复气泡」口径；超时仍由 provider 的 `timeout` 硬停。
- token / 费用：新增 `usage_meter.py`，只按类别打
  `in≈N tok / out≈M tok`；`chat.usage_log` 默认关，不记正文 / URL /
  key / 原图名。
- 系统钥匙串：新增 `secrets_store.py`，环境变量优先；`chat.keyring`
  默认关，`chat.key_file` 可选且 POSIX 下必须是 0600，否则拒绝读取。
- ① 标注报告弹窗新增「保存草案到 manifest」按钮：只写
  `annotation_draft`，人工确认后仍走 `commit_changes()`。
- ③ `agent.enabled=true` 且 `max_steps>1` 时，对话走
  `agent_core.run_loop`；默认关，失败仍静默回 idle；不翻案
  `chat.enabled=false` 的零网络默认。
- ⑤ 右键新增「发送办公事件…」：先过 `cloud_ready` 四项；未就绪只提示、
  零网络；就绪后由 `http_poster()` 直投 https，只发
  kind / text / emotion，不执行办公动作、不回传确认。

### 保护与依赖

- 零新 Python 依赖；`keyring` 只是可选运行时导入，不进 CI 五包。
- 保护 7 项自 `991853b` 零 diff；本批未再动 manifest 两项哈希。
- 干净 venv 五包可收集全部新增节点；GUI 文件仍只 skip 1 个模块。

## v0.3（Ⅳ 档授权实现）

### 基线校准

- W4 五键（joy / sleepy / angry / sad / shy）运行时全部加载；此前
  `_load_expr_overlays()` 只循环 joy / sleepy，生成得出、运行时看不见。
- MCP 启动日志「无 socket」改为「无网络 socket」。
- 旧节点 `test_new_overlay_keys_render_without_new_states` 更名为
  `test_new_overlay_keys_generate_without_new_states`，渲染另由 GUI 节点验证。

### 行为变更

- ① 标注草案：新增可选 `annotation_draft` 字段与写入口，只写草案、
  不展开到 parts；人工确认后仍走 `commit_changes()`。
- ② 中间帧：新增 `frame_redraw.py` 与可选 `expr_frames`；运行时首次取图
  烘焙、之后只切索引，`_pick_frame()` 内不重新合成。
- ③ L2 循环：新增 `agent_core.py`，工具白名单 + max_steps + timeout 硬停，
  只回候选 / 报告，不 commit、不写 manifest。
- ④ 多 Agent：新增 `multi_agent.py`，配置期串行 fan-out 与冲突标记；
  不启动线程 / 进程，不自动裁决。
- ⑤ 云办公：新增 `cloud_office.py`，默认关、四项就绪才投递，
  只回候选 / notify，不自动执行、不回传确认。
- ⑥ 权重：新增 `weights.py`，只解析用户自备路径，不下载、不进仓。
- ⑦ 授权已用：核完 STATES / 图集 / 词表 / 取帧 / 存盘六处后判定本次
  不新增状态；`expr_state.py` / `anim.py` 零改动，哈希不变。

### 保护与依赖

- `manifest_io.py` / `manifest.schema.json` 因 ① 授权改动，同一 commit
  重订哈希；其余保护项自 `06008c9` 零 diff。
- 零新 Python 依赖；⑤/⑥ 默认关、不进 CI 五包；干净 venv 仍可收集全部新节点。

## v0.3 边界（R1，仅文档）

- 新增 `docs/HANDOFF_V0_3.md`：Ⅳ 档七项边界一次摊完。
- 每项写明结论落层、允许动的文件、断言清单、三档状态与停线。

## v0.2.2（本地 MCP 收窄版）

### 行为变更

- 新增 `--mcp-stdio`（默认关）：本地 stdio JSONL 窄协议，方向无关，
  只实现 `tools/list` / `tools/call` / `notify`；没有网络 socket、不监听端口
  （Qt 事件循环自用的未命名 Unix socketpair 不计），
  `stdout` 只走协议，原有 print / warn 改走 `stderr`。
- 工具白名单五个：`get_health` / `get_allowed` / `get_manifest_item` /
  `propose_candidate` / `notify_bubble`；不暴露 commit、写盘、exec。
- 外部通知唯一落点仍是 `arbiter.request("interaction", "bubble"/"expr", ...)`：
  不新增 `"agent": 2`、不改 `_render_rgba` / `self.base`、不写 manifest。
- 办公闭环第一版：单向播报 + 点一下收起气泡（本地确认）；不回传外部
  （Q4a 已拍板，避免长出反馈回路）。
- `propose_candidate` 只回正规化候选（`persisted: False`，默认零勾选）；
  `get_manifest_item` 只回 basename 与白名单字段，不回绝对路径。
- 协议层零新 Python 依赖：标准库 `json` / `io` 即可；干净 venv 五包
  能直接收集 `test_mcp_*`，GUI 文件仍只 skip 1 个模块。

## N1（v0.2.1）

### 行为变更

- **B-4 说话驱动嘴型切档**：`mouth_dir` 若按 `mouth.open` 的命名约定
  （`<stem>_mouth_<closed|smile|o>.png`），启动时加载同族档位并在素材分辨率
  各合成一次；A1 流式 chunk / 回复气泡 / TTS 播放期间按 0.16s 在**已预计算
  的显示帧**之间切换，窗口结束后回到 `mouth_dir` 静态档。不符合约定的
  单档覆盖层行为不变；同族缺档静默跳过。`STATES` / 词表 /
  `ExprBank.apply` / manifest schema 全不动，帧循环里不做任何合成。
- **ASR UI**：`voice.enabled=true` 且 `voice.asr` 命令可用时，右键新增
  「语音输入…」；选音频文件后由后台线程调 `transcribe()`，识别文本复用
  `_chat_send` 发话，不另开通道。未配置时菜单项置灰；默认仍关。
- **TTS 非阻塞**：回复后的 `speak()` 从 GUI 线程移到 QThread，长命令不再
  卡住动画；说话窗口由 worker 生命周期兜住，失败静默。
- 测试：新增 Qt-free `tests/test_mouth_runtime.py`（三档发现 / 缺档静默 /
  路径守卫 / 切档时钟）；GUI 冒烟补三档切换、单档静态回退与预计算断言
  （CI 五包继续 skip 该文件）。

## W4~W7（本地未 push）

### 行为变更

- **W4 更多表情**：封闭覆盖层键扩到 `joy / sleepy / angry / sad / shy`；
  基态绑定固定为 `smile→(joy, shy)`、`half→(sleepy, sad)`、
  `surprise→angry`，同基态多张按元组顺序取第一张。`mood_hint` 命中且
  该 SKU 有对应覆盖层时优先取它，但仍不改状态名。`STATES` 与
  `derive_allowed()` 不变；`angry/sad` 补一道眉毛，参数全 0 也有可见像素。
- **W4 边界**：B-4 说话驱动嘴型、整帧重绘 + 中间帧不在本轮，单列子轮。
- **W6 按 SKU memory + 独立 Agent**：新增 `memory_store.py`
  （当时按 SKU 落盘，当前桌宠运行时用 `~/.config/desktop_pet/memory/<sku>--<stem>.json`；显式触发词、tmp +
  `os.replace`、0600、sku 守卫、同 SKU warn 去重、不喂 `derive_allowed()`）
  与 `agent_bridge.py`（JSONL/stdio 窄协议，Agent 只做触发源）。
  `agent.json` 新增 `agent` 段；`provider.surface=agent_stdio` 时
  `stream_chat()` 走子进程，回复仍是同一套 parse / clamp /
  `arbiter.request("interaction", ...)`。
- **W7 对话语义与语音**：回复新增可选 `mood_hint`（封闭键）与 `remember`
  （显式要求记住时写入 memory）；system prompt 注入结构化记忆短句。
  新增 `voice_io.py`：TTS 接在回复气泡后，默认关；ASR 仅提供函数，
  UI 入口留独立轮。TTS/ASR 都只调外部命令，无新依赖、不进 CI 五包。
- **W5 切割质检**：新增 `cut_quality.py`（白边 / 阴影 / 软边 / 覆盖率 /
  毛刺打分）、主界面「切割质检…」只读弹窗，以及
  `launch.py --batch-report DIR [--report-out FILE] [--recursive]`
  批量只读报告。打分不覆盖人工选择，不自动重切。

## 移除主界面 AI 切割（本地未 push）

### 行为变更

- 主界面图片组只保留「手动框选」；「AI 切割（框手动）」「贴内层黑边」
  「文本引导（会上传图片）」三个控件及 `_ai_cut_flow` / `_AICutPromptDialog`
  / `_sync_cut_mode` / `_cut_flow(auto_seg=True)` 一并删除。
- `desktop_pet/ai_cut_box.py` 与 `tests/test_ai_cut_box.py` 删除；文本引导
  隐私测试同时移除。手动框选、补点、剪切预览与 `launch.save_cut_source()`
  落盘路径不变。
- 保留：向导 AI 抠图（`ai_generate.json`）、「AI 标注报告…」（只读）、
  齿轮旁 AI 模型接口与「AI 生成参数…」（`ai_motion.json`）。

## AI 生成动作参数 / 表情（本地未 push）

### 行为变更

- 主界面齿轮旁新增 **AI** 圆形按钮：「模型接口」弹窗填写请求地址 / 模型 ID /
  API 密钥，可点「测试连接」发一条极短请求；保存写入本地 `ai_motion.json`。
- 主页「AI 切割（框手动）」：框必须人画，SAM/GrabCut 只做框内像素；不再让
  视觉模型猜框，图片也不上传。模型框太小/为空导致的失败随之消失。
- 主界面「贴内层黑边」默认勾选；AI 切割开始前恢复「要切成什么？」提示，
  文字只用于提示框选和预览标题，不上传、不参与分割。
- SAM 返回 <0.5% 的异常小掩膜时自动整图重估，仍无效才提示换手动/补点。
- 新增「文本引导（会上传图片）」实验入口：默认关，勾选即同意上传；
  文本 → 模型出框 → 本地切割，失败自动回手动；日志不打原图名。
- 向导 AI 抠图补 fake 端到端（候选 → ChangeSet → validate → 读回）；
  真实 rembg 模型下载受限，登记为环境限制。
- W3 AI 自动标注改为只读报告：新增 `ai_annotate.py` 与「AI 标注报告…」
  入口，输出眼眶/嘴/发缕/摆动候选坐标；不写 manifest、不改 schema、
  不自动判真眼。
- W4 在语义红线处暂停：`angry/sad/shy` 不注册 STATES，映射到已有状态
  属产品决策；B-4 说话驱动嘴型另需切档口径。未 push、未打 v0.2。
- LongCat 的思考开关按官方参数发 `thinking={"type":"disabled"}`（不再发布尔值），
  视觉框实测从 49s 降到 2~3s；其它兼容服务保留 4096 tokens / 90s 兜底。
- 只拿到 `reasoning_content` 时提示「增大 max_tokens 或换非推理模型」。
- 设置「动作参数」组新增「AI 生成参数…」：用独立 `ai_motion.json` 调
  OpenAI 兼容 `chat/completions`，一次返回九项 `items[].anim`、逐区域
  `hair[] / cloth[]` 的 `amp / dir / bias`，以及 `joy / sleepy` 两个表情覆盖层。
- AI 只给几何参数，不发明状态名；joy / sleepy 是封闭白名单，写入
  `items[].expr_overlays`，运行时由 PetWindow 读 `<stem>_joy.png` /
  `<stem>_sleepy.png` 合成，缺文件回退原帧。
- 默认零网络：只有点按钮才发请求；缺 `base_url` / `model` / 密钥
  （弹窗保存或环境变量 `DESKTOP_PET_AI_MOTION_KEY`）时在发请求前直接失败，
  参数不动。
- 返回的 JSON 逐项夹取（anim 九项 / SWAY_RANGES / smile_geometry 参数区间）；
  弹窗逐项勾选，「当前 → 建议」可见；未勾选字段逐字节保持原值。
- 任何失败（网络 / 429 / 5xx / 非 JSON / 结构不对 / 写盘失败）都整体回手动，
  不产生半份参数。

### 数据格式

- `ExprBank.STATES` 七态 → 九态（`joy`、`sleepy` 追加在末尾，不挪旧下标）；
  ExprBank 不为这两个状态烘焙贴片，`apply()` 无 patch 时原样返回。
- manifest 仅新增可选字段 `items[].expr_overlays`
  （`{状态: {overlay, source, params}}`），不升 schema；
  `validate_manifest` 不拒绝未知 item 字段。
- 覆盖层 PNG 与 manifest patch 都作为 `ChangeSet.files` /
  `ChangeSet.manifest_patch` 交给 `upgrade_core.commit_changes()`；
  不新增第二条写盘路径，不改 base / mask，失败整体回滚。

### 测试

- 测试数与 hash 以 `pytest -q` / `git log` 当前结果为准，本文不写死。
- `test_ai_motion.py` 用 fake provider / 注入 opener，CI 永不连真实 API。
- `joy / sleepy` 不注册 `expr_state.STATES`，只做覆盖层键：运行时
  `smile → joy`、`half → sleepy`；默认勾选为零，逐项确认后才写入。
- 保护文件自 `7531ff3` 零 diff（含 `expr_state.py`）；tag `v0.1` 不移动；
  无权重、无新依赖。硬约束与 Go/No-Go 见 `HANDOFF_AI_MOTION.md` §8。

## AI 生成候选入口（B-3 首期，本地未 push）

### 行为变更

- 主页「图片」组新增「抠图方式：手动框选（默认）/ 本地 AI 抠图」；AI 只
  替换「框取 + 抠图」，落盘仍是同一份 `self._cut`，后续眼睛 / 摆动 / 生成
  完全共用。
- 新建 SKU 增加「手动切割（默认）/ AI 生成」二选一入口（`new_sku_wizard`）。
  「AI 一键」收窄为**一次请求出全部候选 + 逐项人工确认**，不等于自动写盘。
- AI 只出 soft alpha / 区域框 / 置信度 / warnings / 出处类别；不做表情贴片、
  不注册 STATES、不端到端自动成品。
- 默认零网络：`ai_generate.json` 不存在或 `enabled=false` 时不发请求；
  远端模式上传默认关，显式勾选后才发送原图字节（不发路径 / key / 日志）。
- `transport=local` 用 `LocalMattingProvider`（rembg，惰性导入）在进程内推理，
  不读 key、不上传；推理在 QThread，UI 不冻结。rembg 为可选本地依赖，
  不进 CI、不进仓库；模型文件由 rembg 放到 `~/.u2net`。
- 失败（缺 key / 超时 / 429 / 5xx / 非 JSON / 依赖缺失 / 候选全无效 /
  写盘失败）一律整体回手动，不留半份 SKU，不产生临时目录。

### 数据格式

- 新 SKU 的 base 由 soft alpha × 原图生成，只作为 `ChangeSet.files` 交给
  `upgrade_core.commit_changes()`；已有 base 拒绝覆盖。
- manifest 仅新增可选字段 `items[].ai_provenance`
  （provider 类别 / confidence / warnings / 是否上传），不升 schema。
- 预览 PNG 同为 `ChangeSet.files`；不写 mask PNG。
- `upgrade_core.commit_changes()` 新增唯一行为：manifest 不存在且调用方给出
  内存 v2 骨架时以其为起点；写盘仍只有这一条路径，失败清理本次新建空目录。

### 测试

- 本地 `pytest -q`：**234 passed**；干净 venv 五包：**228 passed, 1 skipped**
  （唯一 skip 仍是 GUI 文件，未新增 GUI 测试）。
- `test_aig_*` 25 个节点，fake provider / 注入 opener；真实 API 不进 CI。
- 保护文件自 `7531ff3` 零 diff；tag `v0.1` 不移动；无权重、无新依赖。

## B-2 smile 独立状态（R2，已接线）

### 行为变更

- `ExprBank.STATES` 六态 → 七态（`smile` 放末尾，不挪旧下标）；删除
  `'smile': 'half'` 别名，`from_agent("smile")` 原样返回 `smile`。
- 运行时词表 `derive_allowed()` 含 `smile`；`clamp()` 放行，不再归一为 `normal`。
- 渲染：PetWindow 读 `items[].smile_geometry.overlay` 合成；**不烘焙 ExprBank
  贴片**，`apply("smile")` 无 patch 时原样返回（回退原帧，不是半眼）。
- R2-A 中间态用 `_UNWIRED_STATES` 显式排除 `smile`；R2-B 接线同 commit 删除，
  不存在「STATES 已含、词表悄悄含」的提交。
- 素材已有 `mouth_dir` 时，B-1 生成侧不画嘴角弧（`mouth_arc: null`），避免双嘴。

### 数据 / 兼容

- `smile_geometry.runtime_consumer` 由 `null` 改为 `"pet_window"`；`mouth_arc`
  可为 `null`，沿用可选字段先例，不升 schema，`validate_manifest` 放行。
- `ExprBank.save()` 图集从六行变七行（`smile` 空 tile）；仓库内无调用方
  （读码结论），外部图集需重生成，加载侧不自动兼容。
- `anim.py:2049` docstring 仍写「6 个」；为守 `anim.py` 零字节不改，注释旧、
  行为不变。
- 向导 `allowed` 提案继续排除 `smile`（proposal-only），与运行时词表不是同一张表。

### 测试

- 本地 `pytest -q`：**209 passed**；干净 venv 五包：**203 passed, 1 skipped**
  （唯一 skip 仍是 `tests/test_pet_window_mouth.py`，未新增 GUI 文件）。
- 保护文件仅 `expr_state.py` 按授权变化；`anim.py` / `arbiter.py` / workflow /
  `manifest_io.py` / schema / `effect_table.json` 零字节。

## B-1 配置期微笑几何数据槽（B-2 后已接线）

### 行为变更

- 向导新增第四个补全器 `expr.smile_geometry`：零 AI、纯几何，输出「眼睛轻眯 /
  嘴角弧 / 腮红 alpha」三组参数与一张独立覆盖层 PNG。
- 只产配置期数据，**不注册 `smile` 状态**：不改 `ExprBank.STATES`、不改
  `smile → half` 别名表、不进 `derive_allowed()` / 向导 `allowed` 提案；
  词表输出与之前逐项相同。
- 不复刻 `mouth.open` 的三档微笑嘴贴片；与已有 `mouth_dir` 不互相写入。

### 数据格式

- 新增可选数据槽 `items[].smile_geometry = {schema, preset, overlay,
  runtime_consumer, params, eyes[], mouth_arc, blush[]}`；`overlay` 指向
  `<stem>_smile.png`（独立 RGBA 覆盖层）。
- B-1 交付时 `runtime_consumer: null`；B-2 R2 已改为 `"pet_window"`。
  `preset` 只允许 `light / medium / strong`，几何数值按画布尺寸裁剪。
- `manifest_io.py` / `manifest.schema.json` 未改：沿用 `mouth_dir` 的先例，
  可选字段不升 schema，`validate_manifest` 原样放行。

### 测试与状态

- Qt-free 断言在 `tests/test_smile_geometry.py`；`pytest -q` 以实际输出为准。
- 三档状态：**已实现** = 几何生成器 + 并排预览 + 人工点选 + 独立覆盖层落盘；
  **已接线** = PetWindow 的 `smile` 分支（B-2 R2 完成）；**待拍板** = 无。

## 嘴型 overlay 运行时（T-M3 ~ T-M5）

### 行为变更

- `items[].mouth_dir` 指向的 PNG 在桌面运行时**静态常驻**：素材分辨率合成一次，
  `base / blink / expr / gaze` 四路全部从合成后的源帧派生；无 `mouth_dir` 时完全不合成。
- 合成只读：不改 `asset.rgba`、不写 manifest、不改 mask PNG；失败（尺寸不符 / 损坏 /
  缺失 / 全透明）一律按无 overlay 处理，基础帧零变化。
- 编辑器 `PetPreview` 仍是独立取帧管线，**首期不同步**，按「显式接受差异」处理。
- 边界与断言见 `docs/HANDOFF_MOUTH_OVERLAY.md`。

### 测试与状态

- 集成断言（C-M1 四路 golden、C-M3a~d 四类失败、C-M5 200 次 apply 零写盘、
  C-M6 保护模块、C-M7 状态表/签名、C-M8 双 SKU）在 Qt-free
  `tests/test_mouth_runtime_ci.py`，CI 五包会真跑；仅需 QApplication 的 200 帧
  真实帧循环留在 `tests/test_pet_window_mouth.py`，CI 五包只 skip 这一个文件。
- 本地 `pytest -q` 以实际输出为准。
- 已实现：静态常驻运行时合成；未做：说话驱动切档、编辑器 `PetPreview` 同步。

## AI 对话接入（A1，默认关闭）

### 行为变更

- **右键「说句话…」**：流式气泡 + 只写 `expr`；`action` 走 `ActionBridge.dispatch`
  既有白名单与确认流程。
- `chat.enabled=false` 时**零网络、不创建 worker**；密钥只从 `key_env` 环境变量读，
  不落盘、不进日志。
- `expr` 与最终气泡走既有 `interaction` 源（矩阵无 `agent` 源）；流式窗口只屏蔽
  `idle→bubble`，`expr/gaze/body` 照常；`arbiter.py` 字节不变。
- 词表启动时反推一次：只取 `expr_state.STATES`、排除 `blink` / `smile`、按逐 SKU
  `effects.enabled` 裁剪；**改配置需重启窗口生效**。
- 无 key / 断网 / 429 / 超时 / 乱码 → 静默回 idle，不弹错误文本。

### 已知增补（原交接文档外）

- `partial_text()`：流式 JSON 只把 `text` 字段的已到达部分冒进气泡，避免先闪
  `{"text":...}`。抽不到 `text` 时：JSON 头部未到 → 返回空串（气泡显示 `…`）；
  非 JSON 纯文本 → 回退为可见原文尾部。最终仍由 `safe_parse` 判定；
  非 JSON 回复会**先短暂显示这段原文尾部，随后回 idle**（不是完全无显示）。
- system prompt 显式包含小写 `json` 字样，作为 `json_mode=object` 的稳妥条件
  （只给 `response_format` 不给指令时，部分实现会失败或返回空）。

### 数据格式

- 新增 `desktop_pet/agent.json.example`；真实 `agent.json`、`*.local.json`、`.env`
  均被 ignore，只提交 example。
- 不写 manifest、不改 manifest v2；`mouth_dir` 此时仅为数据槽，运行时消费由后续
  嘴型 overlay 落地。

### 测试与状态

- A1 交付时为 **133 passed**（pre-A1 基线 108，历史值；以 `pytest -q` 为准）。
- 已实现：A1 对话（默认关闭）；`mouth_dir` 的运行时消费在后续嘴型 overlay 落地；
  待 v0.1.1：生成式候选、心跳、滚动摘要、mood_hint。

## 能力补全向导（首期）

### 行为变更

- **新增六步「能力补全向导」**（`upgrade_wizard.py`，主界面唯一入口）：
  选 SKU → 体检 → 挑补全器 → 并排预览 → 落盘 → 报告。纯本地、不联网。
- **首期三个补全器**：`mask.from_ellipse`（椭圆 socket，已有 mask 跳过、逐只点选）、
  `mask.domain_hint`（只读候选框）、`mouth.open`（独立覆盖层 PNG）；
  第四个 `expr.smile_geometry` 见上方 B-1 节。
- **体检面板**：把 Issue #1/#2、25° 未标定、`smile` 独立状态列成可见清单；
  `smile` 标 `v0.1.1` 且不可勾选，不自动关 Issue。`bias` 行已在 C-5 改为
  「已暴露」。
- **落盘闸门**：逐候选 `commit` 只返回 `ChangeSet`，由 `upgrade_core` 统一
  过 `validate_manifest`、原子写、失败整体回滚；路径锁死在当前 SKU 目录。
- **`allowed` 只产提案**：运行时词表由 `derive_allowed()` 从 `expr_state.STATES` +
  `ActionBridge.registry` + `effects.enabled` 反推；向导提案不写词表，且不含
  `smile` / `blink`。

### 数据格式

- v1 manifest 首次落盘时走 `manifest_io.v1_to_v2` 同一迁移入口，转 v2 后再
  应用补丁；不另写转换。
- `items[]` 可带可选 `mouth_dir` / `mouth_level`；运行时由 `PetWindow` 在
  素材分辨率合成（见「嘴型 overlay 运行时」节），`anim.build_expr_bank()` 不参与；
  `ExprBank.STATES` 与 `smile → half` 别名不变。

### 测试与状态

- 向导交付时为 **108 passed**（pre-wizard 基线 93，历史值；以 `pytest -q` 为准）。
- 三档状态：**已实现** = 六步向导 + 首期三个补全器；**已接线** = `mouth_dir` 静态常驻；
  **待拍板** = `smile` 独立状态、配置期生成式候选（AI 范围页）。
  `derive_allowed()` 已在 A1 对话里落地，向导提案不写词表。
- Step 1 的「smile 独立状态」只是体检项，标 `v0.1.1`，**不代表状态表能动**；
  B-1 补的是几何数据槽（见上节），不是 `smile` 状态。

## 摆动收敛（逐区域幅度 / 方向 / bias）

### 行为变更

- **编辑器「头发 / 衣服」合并为「摆动」页**：同一张列表（类型 / 区域 / 摆动轴 /
  幅度 / 末端），每行可单独调幅度（0~3.0×）与摆动轴。
- **「方向」改称「摆动轴（往返轴）」**：它定义的是来回摆的轴，不是「往哪边飘」；
  运行时九宫格同步改称「整体漂移方向」。
- **轴与丝长夹角 < 25° 时自动取垂直分量**：避免沿丝长方向出现拉长 / 压缩；
  列表行内以 `⊥` 提示（保存的 `dir` 仍是用户所选值）。
- **新增 `bias`（角度偏置，度）**：`angle = A·sin(ωt) + bias`，走同一个 angle
  通道，`swing_all` 未改；`bias=0` 时逐帧结果与旧实现一致（有 golden 测试）。
- **自定义轴恢复内摆保护**：向身体内侧的目标摆幅仍为外摆的 60%；外缘临透明的
  发丝保持原例外。
- **像素位移上限合并**：逐区域 3× 叠运行时 3× 不再到 9×，单块区域发梢位移
  上限 14px（`MAX_SWAY_SHIFT_PX`）。
- **调参落盘拆分**：拖幅度 / 改方向只写 JSON（`masks_dirty=False`），不重写
  也不删除 mask PNG；增删区域仍走完整保存。

### 数据格式

- sidecar（`<stem>_hair.json` / `<stem>_cloth.json`）与 manifest 的
  `hair[]` / `cloth[]` 逐项支持 `amp`（0~3，缺省 1.0，等于 1.0 时省略）、
  `dir`（0~360，`null` = 沿法线，缺省省略）、`bias`（-45~45，0 时省略）。
- `manifest.schema.json` 新增 `$defs.swayWisp`，`hair` / `cloth` 共用；
  `manifest_io.validate_manifest` 同步校验，口径常量 `SWAY_DEFAULTS` /
  `SWAY_RANGES` 与 schema 由一致性测试钉住。
- 运行时配置 `~/.config/desktop_pet/motion.json` 改为按 SKU：
  `{"skus": {"<sku>": {"scale": 1.0, "dir": null}}}`；旧扁平格式读取时降级、
  不自动写回，用户下次修改才按新格式保存，且保留其他 SKU。

### 已知边界（显式接受，不是待修 bug）

| 事实 | 原因 / 处理 |
| --- | --- |
| `dir` 是往返轴，不是单向偏置 | 由正弦驱动；要单向飘需另加 bias，已保留字段 |
| 方向只有 8 档，无逐区域风力 / 相位 | 未实现；当前共用 `wind_speed / amp / stiffness / damping` |
| `bias` 已支持（C-5 已暴露到「摆动」页行内控件） | 旧句「UI 不暴露」已作废；上下限与 `SWAY_RANGES` 同源 |
| 结构性修改（增删区域 / 改眼眶 / 时间轴）仍整体重建引擎 | 纯调幅度 / 方向已走 `apply_params` 就地更新 |
| `swing_all` 单帧 512² 5.8ms / 1024² 18.1ms | 口径：同机同图、3 块区域、7 次中位数、T-S1 之后；内核未改，拖动流畅来自 `apply_params` 就地更新 + 80ms 预览合并，不是内核提速。大图预览仍有轻微掉帧风险，未做降采样 |
| 运行时逐区域参数与右键「整体漂移方向」互不读取 | 两个概念，文案已区分 |

摆动是 `arbiter` 之外**显式接受的例外**：它是 30fps 连续物理量 + 逐实例交互，
不塞进 `resolve()`（离散事件状态机）。状态归属如下，任何一处不得反向覆盖：

| 状态 | 唯一写者 | 读方 |
| --- | --- | --- |
| 编辑器 `_cut["hair"]` / `["cloth"]` | `_amp_cell` / `_set_sway_dir` / `_annotate_sway` | 预览、sidecar |
| `<stem>_hair.json` / `_cloth.json` | `save_hair_polys()`（调参只写 JSON） | `load_hair_sidecar` |
| manifest `hair` / `cloth` 数组 | `map_hair_wisps()` | `hair_from_dicts` |
| `asset.motion`（共享对象） | 构建期一次 | 运行时只读（逐实例倍率不写回） |
| `motion.json` 的 `skus.<sku>` | `_apply_motion_scale` / `_set_motion_dir` | 当前窗口 |

> 逐区域 `amp` / `dir` / `bias` 的唯一真源是 **manifest 的 `hair` / `cloth` 数组**；
> 编辑器态、sidecar、`asset.motion`、`motion.json` 都是它的上下游投影，
> 任何一处不得反向覆盖。
>
> 例外说明：`motion.json` 是**用户调参覆盖层**（只存整体漂移 `scale` / `dir`），
> 读时覆盖 manifest / `asset.motion` 的默认值，仅在用户主动调参时写，
> **manifest 不被反写**；两者都有值时运行时以 `motion.json` 为准。

## 收敛轮（单一状态源 / 仲裁 / manifest v2）

### 行为变更

- **眨眼默认观感保持不变**：`half:false`（默认）前半段仍是 `make_blink_frames`
  的 0.55 遮挡过渡帧，后半段 cover=1.0 全闭。0.55 帧是**遮挡式**（把上眼睑
  压下来的部分填成肤色），眼球几何零形变，不是压缩式。
- **`half:true` 是新增可选**：只在时间轴 item 显式写 `"half": true` 时，前半段
  改用 `ExprBank.apply(base, "half")`（按真实 socket 遮挡、睑缘复用 lash 层）。
- **全闭眼统一**：运行时时间轴眨眼与 idle 随机眨眼都取 `make_blink_frames`
  的 `frames[-1]`，不再出现两套全闭实现。
- **表情 / 视线 / 气泡统一由 `arbiter` 仲裁**：`timeline(3) > interaction(2) >
  idle(1)`；blink 通道只允许时间轴写；交互后 3 秒内 idle 效果不打断。
- **多眼素材**：`active_eye_parts` 过滤后，`mask=null` 的眼不参与眨眼/视线/表情
  （之前会跟着闭眼）。过滤只改「哪些索引参与」，不改索引本身。

### 数据格式

- manifest 支持 `schema_version: 2`：`parts[]`（`id / eye_index / group /
  eye_level / mask / channel`）与 `timeline.items[]`（`group / t / hold / half`）。
- `eyes / eye_level / eyes_mask / blink` 在 v2 下是**派生视图**，由 parts/timeline
  反推；旧渲染路径不用改，值永远与 parts 一致。
- 组号统一为字符串 `g{n}`；读取层只归一化一次，下游不再判类型。
- 眼球通道：`file_idx = i // 2`，`channel = R / G`（B 恒为高光）。
- 迁移工具：`tools/migrate_manifest_v1_v2.py`（`--check` 纯只读）。

### 已知差异（显式接受，非缺陷，C5b 已关闭）

- 右键「单眼眨一下」的 `wink_l/wink_r` 仍走 `ExprBank` 单眼贴片；它与整帧
  `frames[-1]` 的全闭观感不完全一致（单眼手势本来就不等于全闭）。
- 编辑器预览的 blink 仍用 `ExprBank` 的 blink 贴片，运行时用 `frames[-1]`。
- 单眼素材（如 9991）的 `wink_l/wink_r` 会退化成同一边，需用逐 SKU
  `effects.enabled` 关掉对应效果。

### 测试与 CI 范围

- `pytest tests` 覆盖纯逻辑 / manifest / 几何层（arbiter、manifest_io、anim 的
  纯函数），不依赖 PyQt6。
- 窗口层（帧循环、QPixmap 转换、真实 tick）**不在 pytest 里**，需要本地
  `QT_QPA_PLATFORM=offscreen` 跑真实素材抽查；CI 全绿不代表全链路已验。
- CI：`.github/workflows/tests.yml`（numpy + opencv-headless + pytest）。

### 数据待办

- `3b3d…`（6 只检测眼，其中 2 只在脚下挂件上）与 `d37e…`（4 只，其中 2 只在
  龙头挂件上）：先用标注工具点清真眼再补 mask；补之前 active=0，不眨眼/不跟视线。
  迁移 report 会打 `[pending 需补 mask]`。
- 三张新补 mask 的素材（`3c1e…` / `9991…` / `da90…_preview_pet`）用的是由
  `eyes` 椭圆生成的 socket（rx+1, ry+1），偏宽松；待抽查「往窄侧移到上限时
  虹膜不压到上睑线」，不通过就逐 SKU 降 amp。
- `da90…_preview_pet` 的坐标基于 509×508 重裁版；换回 3.3MB 原图时必须整套
  重标 eyes + mask。
