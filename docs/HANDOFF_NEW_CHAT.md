# 新对话交接：功能总览与当前状态

用于在新会话里快速恢复上下文。以本文件为准；更细的历史见
`docs/CHANGELOG.md`，运行口径见 `README.md`。

## 一、项目是什么

「图片转桌宠」：把一张白底角色图切成素材，生成 manifest，再由 Qt 桌宠
运行时显示、眨眼、做表情，并接入 AI 对话 / 会议 / 联网检索。

- 仓库：`/home/wxx/my_project/Desktop-Pet-Cutter-Generator`
- 分支：`main`，HEAD `ea591d4`（R0 发布点），**工作树有大量未提交改动**
- 运行：`python3 desktop_pet/launch.py`（flat import，不是包内相对导入）
- 依赖：`opencv-python`、`numpy`、`Pillow`、`PyQt6`；可选 `pymatting`

## 二、当前工作树状态

- 订正前已有 23 个受跟踪文件修改；本次文档订正后为 26 个。未跟踪文件共 9 个：
  `web_search.py`、`memory_ui.py`、`doc_reader.py`、`DAILY_2026-11-27.md`、
  4 个测试和本交接文档；按文件大小和常见密钥格式初筛，未发现大文件或疑似明文密钥。
- 未 commit、未 push。**提交需单独授权**，建议拆批：
  `feat(memory)`、`fix(ui)`、`feat(meeting)`、`feat(doc-reader)`、
  `feat(web-search)`、`docs`。
- 保护项（任何改动都不许碰，校验命令见第五节）：
  `anim.py`、`arbiter.py`、`manifest_io.py`、`manifest.schema.json`、
  `effect_table.json`、`expr_state.py`、`.github/workflows/`。
- `docs/images/` 永不入库。

## 三、功能总览

### 1. 素材生产（基础链路）

- 框选身体 / 眼睛 / 发缕，补点，生成切图与 `manifest.json`。
- 眼睛眼眶 mask、眨眼半眼、表情覆盖层；缺覆盖层时按 `OVERLAY_FALLBACK`
  降级到基态（`joy/shy→smile`、`sleepy/sad→half`、`angry→surprise`）。
- 相关核心文件属于保护项，不要改。

### 2. 桌宠运行时

- 透明置顶窗口、拖动、滚轮缩放、看点跟随、落地回弹、待机动作编排。
- 头顶气泡：自绘圆角白底（透明窗里 QSS 背景不生效），宽度 48–320px，
  高度按字体度量逐次重算；从第一个字开始流式显示。
- `chat.bubble_chars` 默认 240（10–400）；`chat.bubble_hold_ms=0` 时按字数
  自动停留 3–12 秒。
- 右键菜单：AI 对话、聊天记录、长期记忆、用量统计、密钥来源等；
  「表情别名表」入口已移除（运行时别名保留）。

### 3. AI 对话

- `chat.enabled` 默认关，关时零网络；配置在 `desktop_pet/agent.json`
  （被 git 忽略，模板为 `agent.json.example`）。
- 支持 OpenAI 兼容接口；按 provider 处理 surface / json_mode / stream / auth。
- 推理模型关思考：`chat.thinking=false` 时对 LongCat、腾讯 TokenHub、
  阿里云百炼工作空间端点发 `thinking:{type:disabled}`。
- 默认 `chat.max_tokens=512`；可在「AI → 限制 Token…」按桌宠覆盖。
- 错误不静默：气泡与面板显示 HTTP 状态 / 服务端原因。
- 对话动作默认不允许 `launch:*`（避免聊天代开计算器），需要时设
  `chat.allow_launch=true`。
- 本地 Agent（`agent.enabled`）目前是「多步自我核对」，不是真正的工具执行；
  v0.3 ③ 的纯循环层可返回 ChangeSet / 报告，聊天 Worker 用它们判断是否继续，
  但不向 UI 交付这些产物，不提交、不写 manifest、不直接操作 arbiter。

### 4. 联网检索（本轮重点）

两条互不影响的通道，均默认关闭：

| 通道 | 开关 | 说明 |
|---|---|---|
| 服务端联网 | `chat.search` | 只对腾讯 TokenHub 写 `web_search_options.enable`；还需控制台开通插件。LongCat / 百炼 deepseek 不支持，自动跳过 |
| 本地检索 | `chat.web_search` + `web_search` 段 | 应用侧调用博查 API，先搜再喂，任何模型都能用 |

本地检索细节：

- 服务：博查 Web Search，默认取 5 条（上限 10）；价格以服务方当期报价为准（历史记录约 `36 元/千次`）。
- Key：环境变量 `BOCHA_API_KEY` 优先，其次 `~/.config/desktop_pet/keys/web_search.key`
  （0600）；`agent.json` 只记路径。
- 模式 `chat.search_mode`：
  - `tool`（默认）：先带 `web_search` 工具请求，模型自主决定搜不搜；
    一轮可并行多个查询，最多 20 次，不够会换关键词补搜；接口不认 tools
    自动退回 `inject`。
  - `inject`：每次提问前先搜一次再拼进 prompt，最稳。
- 结果处理：URL 去重；过滤黄历 / 万年历 / 财神 / 星座 / 算命 / 解梦等噪声
  （问题本身在问这些时不滤）；提示词要求简短查询词、不加日期、核对地名。
- 来源：回答正文没带链接时，自动附「来源：标题 + URL」（最多 5 条）；
  带来源时气泡上限临时放宽到 400 字，完整内容仍进聊天记录。
- 缓存：同一查询 300 秒内复用，避免重复计费。
- 配置入口：AI 助手面板「联网搜索（可选）」（地址 / key / 条数 / 测试）；
  每只桌宠用「AI → 联网检索（本地）…」开关，用「联网模式…」选 tool / inject。

### 5. 长期记忆与聊天记录

- 记忆：`~/.config/desktop_pet/memory/<sku>--<stem>.json`，0600、原子写；
  仅「记住…」或治理窗口显式操作才写。
- 治理窗口：桌宠空间卡片「AI → 记忆…」或右键「长期记忆…」，可查看、
  过滤、编辑、勾选删除、清空。
- 聊天记录：`~/.config/desktop_pet/chat_history/<sku>--<stem>.json`，
  最近 200 轮，可查看 / 勾选删除 / 清空。
- 两个窗口的桌宠下拉显示人设 `label`，落盘键仍是 `<sku>--<stem>`；
  旧版未分桌宠的 `custom.json` 作为独立条目保留。

### 6. 办公桌开会

- 1–4 只桌宠，各自用自己的人设和自己的接口；主持人默认第一只，坐正中，
  结束后做总结（用量单独记 `meeting_host`）。
- 「讨论到底」最多 8 轮；按句识别同意 / 分歧，收敛即停。
- 实时显示、可停止（零残留请求）、历史记录（`meeting_history.json`，
  最多 50 条）、载入后继续讨论、删除。
- 「资料…」可读本地文本 / 代码 / `.docx`，最多 6000 字，只读不落盘；
  PDF 与旧版 `.doc` 明确不支持。
- 「联网」勾选：由主持人做多轮检索（默认先拆 3 条，目标 10 条，最多 20 轮），
  结果按 URL 去重后**全桌共享一份**，不让每只各搜。

### 7. 人设卡

- `~/.config/desktop_pet/persona/<sku>.json`，只读、封闭字段白名单；
  遇到未知字段时整张卡不加载，回默认口吻，不向调用方抛异常。
- 开关 `persona.enabled` 默认关，与对话 / 生成 / Agent 互不影响；
  只影响口吻，不进入收敛判定。
- 长的蒸馏提示词在 `docs/persona_optimize_prompt.md`，不进运行时。

### 8. MCP / 接 Trae

- `--mcp-stdio` 支持标准 MCP：`initialize`、`tools/list`、`tools/call`。
- 工具白名单共 6 个：`get_health`、`get_allowed`、`get_manifest_item`、
  `propose_candidate`、`notify_bubble`、`ask_pet`（详见
  `HANDOFF_MCP_OFFICE.md` §3）；内部窄协议另保留 `notify`。
  `ask_pet` 需 `chat.enabled=true` 且 `mcp.allow_ask=true`。
- `.trae/mcp.json` 已用 `${REPO_ROOT}` 占位，本机使用前替换为绝对路径。
- 尚未做：桌宠作为完整 MCP server 暴露编辑能力；或桌宠调用 Trae CLI。

### 9. 其他

- AI 助手面板「AI 功能」只保留「办公桌开会…」；其余入口已删（后端保留）。
- AI 开关保留 5 项：对话、用量记录、本地 Agent、多 Agent 配置期、云办公。
- 服务端联网探测入口仍在（菜单「服务端联网…」），只验证字段不被拒，
  不代表真的搜索。
- 云办公、语音、系统钥匙串、多模型路由：有配置键、无完整 UI，默认关。

## 四、配置速查（`agent.json`）

```json
{
  "chat": {
    "enabled": false,
    "base_url": "<服务方地址>",
    "model": "<模型 ID>",
    "key_env": "DESKTOP_PET_API_KEY",
    "thinking": false,
    "max_tokens": 512,
    "bubble_chars": 240,
    "search": false,
    "web_search": false,
    "search_mode": "tool",
    "allow_launch": false
  },
  "web_search": {
    "provider": "bocha",
    "endpoint": "<搜索服务地址>",
    "key_env": "BOCHA_API_KEY",
    "key_file": "",
    "max_results": 5,
    "timeout_ms": 10000,
    "freshness": "noLimit"
  },
  "skus": {
    "<sku>": {
      "pets": {
        "<stem>": {
          "chat": {
            "base_url": "<按桌宠覆盖>",
            "model": "<按桌宠覆盖>",
            "web_search": true,
            "search_mode": "tool"
          }
        }
      }
    }
  }
}
```

单只桌宠的接口 / 人设 / 开关都写在 `skus[<sku>].pets[<stem>]`；旧 SKU 级
配置作为默认值回落。

## 五、测试与校验

```bash
# 全量（系统 python3，PyQt6 可用）
QT_QPA_PLATFORM=offscreen python3 -m pytest -q

# 干净 venv（无 PyQt6，验证 Qt-free 收集）
MPLBACKEND=Agg /tmp/petvenv2/bin/python -m pytest -q

# 保护项零 diff
git diff --name-only ea591d4 -- desktop_pet/anim.py desktop_pet/arbiter.py \
  desktop_pet/manifest_io.py desktop_pet/manifest.schema.json \
  desktop_pet/effect_table.json desktop_pet/expr_state.py .github/workflows/
```

- `scope: local_worktree_only`：系统 `705 passed`；干净 venv `686 passed, 1 skipped`；
  保护 7 项相对 R0 `ea591d4` 零 diff。测试数字沿用本批历史回执。
- R0 发布点：`origin/main = ea591d4`，发布回执为系统 `646 passed`、干净 venv
  `627 passed, 1 skipped`；本批工作树数字不算远端结果。
- R0 按批次提交（C0–C9，功能与对应测试同批，C9 文档独立）。annotated `v0.3.3`
  对象 `21504406…` 指向 commit `ea591d4`，两者分记；共 8 条 tag。
- R0 四条补充核对（人设注入与收敛、联网默认态、`ask_pet` 授权、C8 接线范围）
  归档于 [PROJECT_STATUS.md §6.2](PROJECT_STATUS.md#62-r0-四条补钉已核实)。

## 六、已知限制

1. 本地检索未做真实长稳测试：目前只用博查 key 跑过简单天气问题
   （1–2 次查询、2–5 秒；费用以服务方当期报价为准，历史单次约 0.036 元）。
2. 会议「讨论到底」遇到来源不同仍可能争论；残缺轮次不据此判分歧，界面不展示末轮共识。
3. 会议回答的来源目前只在提示词层要求，没有像单只对话那样自动补脚注。
4. 本地 Agent 不是真正工具执行，只是多步自我核对。
5. DeepSeek 的「联网」实为服务端能力，当前配置的百炼端点实测没有检索痕迹；
   要联网请走本地检索。
6. 语音 / 云办公 / 钥匙串 / 路由只有配置键，没有完整 UI。
7. 服务端联网探测只证明字段不被拒，不证明真的检索。

## 七、待办 / 候选（未授权，不跟车）

- 会议回答自动补来源脚注。
- DuckDuckGo 免费抓取作为博查兜底（能用就用，失败明说）。
- 工具模式的判断轮 token 计入用量统计。
- Trae 接入方向：桌宠做 MCP server，或桌宠调 Trae CLI / API。
- 记忆治理 UI 已落地并移出候选池；三个候选功能仍为：主动性、记忆自动抽取、多模态截图。

## 八、新对话开场可直接粘贴

```text
项目：/home/wxx/my_project/Desktop-Pet-Cutter-Generator
先读 docs/HANDOFF_NEW_CHAT.md、docs/CHANGELOG.md 顶部和 README。
约束：不要碰 anim.py / arbiter.py / manifest_io.py / manifest.schema.json /
effect_table.json / expr_state.py / .github/workflows/；docs/images/ 不入库；
未授权不 commit / push；默认零网络，联网开关各自独立。git status / pytest -q / git log 等只读核查随时可做。
当前工作树有大量未提交改动，HEAD 仍是 ea591d4。
```
