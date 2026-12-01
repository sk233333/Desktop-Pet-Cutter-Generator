# v0.4.0 交接文档（2026-12-01）

> 本文件随 **v0.4.0** 一起提交。精确提交点以 `git describe --tags --always`
> 或 `git log -1` 为准；标签说明里写了本版主题。

## 1. 快速开始

```bash
cd /home/wxx/my_project/Desktop-Pet-Cutter-Generator

# 启动桌面应用
python3 desktop_pet/launch.py

# 全量测试（必须离屏，不碰真实显示器）
QT_QPA_PLATFORM=offscreen python3 -m pytest -q

# 当前版本
git describe --tags
```

本机基线：

- Python 3.10.12；PyQt6 6.12.0（用户级安装在 `~/.local`，Qt 6.12.0）。
- 本版结束时全量测试 **776 passed**；其中 GUI 相关
  `tests/test_pet_window_mouth.py` + `tests/test_v032_meeting.py` 共 58 passed。
- 已做离屏冒烟：娱乐讨论窗口建席位、圆形头像、逐席音量/静音、续跑渲染、
  音色对话框取值均正常。
- 仓库没有 `requirements.txt`，运行依赖以本机 `~/.local` 已装包为准
  （PyQt6；抠图/透明化另需 numpy / opencv / Pillow 等）。补依赖清单可作为
  下一个版本的第一件事。

## 2. 本版新增（v0.4.0）

### 娱乐讨论（语音，默认关）

- 入口受 `agent.json → entertainment.enabled` 控制，默认关闭。
- 5 个场景：单人 / 双人 / 三人 / 六人 / 十二人；席位不足自动补「嘉宾」。
- 微信式聊天：右侧气泡 + **圆形头像**（运行时把方形立绘裁圆并缓存到
  `$TMPDIR/desktop_pet_avatars/`，因为 QTextBrowser 不支持 CSS 圆角）。
- 音档与接口按**形象（SKU + stem）**隔离：
  - 音档：`~/.config/desktop_pet/voice/<sku>__<stem>.json`；
  - 旧 `<sku>.json` 继续作为同 SKU 的兜底，未单独设置的形象自动沿用；
  - 参考音频在 `voice/refs/`，文件名带 `sku_stem_` 前缀，记录真实 sha256。
- 席位菜单：静音 / 音量 ±10% / 单独试听 / 音色…；真实席位还有
  「接口 / 模型」子菜单，按形象绑定，绑定结果只影响这一只。
- 嘉宾可在本场选 9 个 Qwen3-TTS 内置音色之一（内存音档，不写盘；
  换场景或重启后失效）。
- 「讨论到底」轮数可配：`entertainment.until_rounds`（1–50，默认 8）；
  历史记录同步最多保留 50 轮。
- 历史窗口：导出 Markdown；「从下一轮继续」恢复场景/席位/音色，
  把旧轮次铺回聊天，并从最后一轮之后继续，完成后合并保存。

### 语音链路

- 优先 Qwen3-TTS 0.6B：`Base` 做零样本克隆，`CustomVoice` 提供 9 个内置音色。
- **按句合成 + 本地缓存**：长回复先切句（`split_sentences`），逐句合成、
  逐句播放；缓存到 `~/.local/share/desktop_pet/tts_cache/`，默认保留最近
  400 段，`DESKTOP_PET_TTS_CACHE` 可改位置。
- 克隆参考音频保存前本地预处理：WAV 转单声道、裁首尾静音、去直流、
  峰值归一、重采样 24k、限制 2–30 秒；非 WAV 在装了 `ffmpeg` 时自动转，
  没装就按原文件保存并提示。
- 克隆真人声音必须在音色对话框勾选授权确认，文案写入
  `reference_consent`（这是自我声明，不做身份校验）。
- 参考文本支持本机 ASR 一键转写（`agent.json → voice.asr`）。
- 播放器顺序：Qwen 子进程 → 外部 TTS 命令 → 仅文本；音频和文本不会同时
  驱动嘴型；静音席只显示文本且不占播放门禁。

### 同批发布的既有未提交内容

本版还一并提交了此前工作区里已完成但未入库的能力：

- AI 助手面板：深度思考、文档阅读、联网检索（默认关，博查，
  `key_env` 默认 `BOCHA_API_KEY`）。
- 记忆治理 UI、按 SKU 的模型配置、聊天历史、用量统计等。
- 会议面板 v0.3.2 接线与其守卫测试。

## 3. 关键文件地图

| 文件 | 职责 |
| --- | --- |
| `desktop_pet/launch.py` | 应用入口 |
| `desktop_pet/ui_app.py` | 主窗口、桌宠空间、音色入口、AI 面板接线 |
| `desktop_pet/pet_window.py` | 单只桌宠窗口、聊天、嘴型、语音调用 |
| `desktop_pet/entertainment_room_ui.py` | 娱乐讨论房间、席位、历史/导出/续跑 |
| `desktop_pet/voice_card.py` | 音档规范（SKU+stem）、预处理、克隆、内置音色 |
| `desktop_pet/voice_picker_ui.py` | 音色对话框（内置/克隆/授权/ASR/试听/安装步骤） |
| `desktop_pet/tts_adapter.py` | Qwen 子进程、按句合成、缓存、安装步骤、播放 |
| `desktop_pet/qwen_tts_worker.py` | 常驻子进程，stdin/stdout 逐行 JSON |
| `desktop_pet/playback_gate.py` | 串行播放门禁（不抢话） |
| `desktop_pet/multi_agent_runtime.py` | 讨论编排（含 `until_rounds`、续跑参数） |
| `desktop_pet/meeting_history_store.py` | 历史落盘、Markdown 导出 |
| `desktop_pet/entertainment_policy.py` | 娱乐开关、席位/轮次上限、预检 |
| `desktop_pet/chat_contract.py` | agent.json 规范化、SKU/形象级接口绑定 |
| `desktop_pet/chat_provider.py` | 流式对话、联网检索注入、取消 |
| `desktop_pet/web_search.py` | 博查检索与缓存 |
| `desktop_pet/memory_store.py` / `memory_ui.py` | 记忆治理 |
| `tests/test_entertainment_voice.py` | 本版新增 12 项：音档隔离/预处理/缓存/轮数/导出 |

## 4. 配置与数据落点

`agent.json` **不入库**（`.gitignore`），模板见 `desktop_pet/agent.json.example`。

- `entertainment`：`enabled`、`scene`、`max_rounds`、`until_rounds`、
  `pool`（可选，按 `sku::stem` 或名字筛选席位）。
- `voice`：`asr`（本机转写命令）、`tts`（外部 TTS 兜底）。
- 全局 `web_search`：`key_env` / `key_file`；单只桌宠用 `chat.web_search`。
- 音档：`~/.config/desktop_pet/voice/*.json` + `voice/refs/`。
- TTS 缓存：`~/.local/share/desktop_pet/tts_cache/`。
- Qwen：venv `~/.local/share/desktop_pet/qwen3tts-venv`，模型
  `~/.local/share/desktop_pet/models/Qwen3-TTS-*`；可用
  `DESKTOP_PET_QWEN_TTS_VENV` / `DESKTOP_PET_QWEN_TTS_MODELS` /
  `DESKTOP_PET_QWEN_TIMEOUT` 覆盖。
- 历史、记忆、密钥等都在 `~/.config/desktop_pet/` 下（0600，只存白名单字段）。

## 5. 不变量与红线

- 娱乐语音、联网检索默认关闭；关闭时不联网、不下载权重。
- 语音降级顺序固定：Qwen → 外部 TTS → 仅文本。
- 音频与文本不同时驱动嘴型；娱乐模式 `_lead` 不参与停线。
- 音档缺 `license` / `source` / `sha256` 一律拒载；未知字段丢弃，数值
  `clamp` 到闭集。
- 历史/记忆只写白名单字段，权限 0600；不存 URL、key、密钥。
- 保护文件保持零 diff（见 `docs/PROJECT_STATUS.md`）：`anim.py`、`arbiter.py`、
  `manifest_io.py`、`manifest.schema.json`、`effect_table.json`、
  `expr_state.py`、`.github/workflows/`。
- 不提交：`desktop_pet/agent.json`、`desktop_pet/assets/`、`docs/images/`、
  `desktop_pet/source/custom/`、任何模型权重。

## 6. 已验证 / 未验证

已验证：

- 全量 776 passed（离屏），包含 GUI 测试 58 项。
- 娱乐窗口离屏冒烟：席位、圆形头像、音量 ×1.5、静音、续跑渲染、
  嘉宾音色对话框。
- `git status` 干净（提交后）；标签 v0.4.0 指向本版提交。

未验证（交接时不要当作已完成）：

- 真实声卡上的播放（`paplay` / `ffplay` / `aplay` / `afplay`）与嘴型同步；
- Windows / macOS 实机；Windows 依赖 `winsound` 分支尚未跑过；
- 真实 Qwen3-TTS 合成（本机模型/venv 是否完整未在本次测试中调用）；
- 非 WAV 参考音频在无 `ffmpeg` 环境的实际听感；
- 12 席同时开语音的长时间稳定性与内存占用。

## 7. 已知限制

- Qwen3-TTS 是整段推理，当前是**句子级流式**，不是 token 级；句与句之间
  有一次播放器启动间隔。
- 首句要等模型加载；之后按句缓存，重复句子不再推理。
- 嘉宾音色只在本场内存生效，换场景/重启即丢失（设计如此）。
- 克隆授权是自我声明，不做声纹/身份校验；预处理只做基础清洗，不是专业降噪。
- 历史最多 50 轮，超出从最早的轮次开始丢弃。
- 按形象的「接口」绑定 UI 只在娱乐房间；桌宠空间的音色选择已按形象，
  但批量管理接口还没有统一入口。
- 安装是「可复制的命令清单」，不自动联网下载模型；PyQt6 之外的运行依赖
  没有 `requirements.txt` 固化。

## 8. 下一个对话建议

1. 先读：`README.md` → `docs/PROJECT_STATUS.md` → 本文件；再跑全量测试。
2. 建议优先做：
   - 补 `requirements.txt`（PyQt6、numpy、opencv、Pillow 等）与可选的
     `scripts/install_qwen_tts.sh`，把安装说明变成可执行脚本；
   - Windows/macOS 播放实测与 `winsound` 分支修正；
   - Qwen worker 增加**分块 PCM 输出**，把句子级流式升级为真正边合成边播；
   - 音档/配音包导入导出（含 refs 与许可三件套）；
   - 克隆参考音频增加可选降噪（`ffmpeg afftdn` / RNNoise）与自动增益；
   - 娱乐历史支持命名、收藏、搜索与批量删除；
   - 联网检索的配额、超时、缓存与提示词注入回归测试。
3. 工作约定：功能默认关；不碰保护文件；不提交 `agent.json` 与素材；
   提交前必须 `QT_QPA_PLATFORM=offscreen python3 -m pytest -q` 全绿；
   涉及语音的改动不要进真实网络/TTS 的自动化测试。

## 9. 交接清单（可直接复制给新对话）

```text
项目：/home/wxx/my_project/Desktop-Pet-Cutter-Generator
版本：v0.4.0（已提交、已打标签并推送；origin/main = 2957da3）
测试：QT_QPA_PLATFORM=offscreen python3 -m pytest -q  →  776 passed
启动：python3 desktop_pet/launch.py
先读：README.md、docs/PROJECT_STATUS.md、docs/HANDOFF_V0_4.md
红线：功能默认关；不提交 agent.json / assets / docs/images / 模型权重；
      保护文件零 diff；语音改动不依赖真实网络与 TTS。
下一步：见 HANDOFF_V0_4.md 第 8 节。
```
