# 图片转桌宠（Desktop Pet Cutter）

![version](https://img.shields.io/badge/version-v1.1.0-blue)

把一张**白底图片**变成一只会呼吸、会眨眼、眼睛跟着鼠标看的桌面宠物。

不用写代码：装好依赖，运行一条命令，按界面点几下就行。
默认不联网；AI 对话、语音、本地 MCP 都是可选功能，默认关闭。

v1.1.0 是语音与对话体验优化版：语音改为按句流式合成，第一句合成完就出声；
回复字数上限可在桌宠设置里自定义（默认 30，可调 10–10000）；修复了 emotion /
action 字段被念出来、长对话后回复变成空壳等问题。Windows / Linux 安装包同时发布。

## 下载即用（Windows / Linux）

到 [Releases](https://github.com/sk233333/Desktop-Pet-Cutter-Generator/releases/latest) 下载 v1.1.0 压缩包：

- Windows：`DesktopPet-v1.1.0-windows.zip`，解压后双击 `DesktopPet.exe`；
- Linux：`DesktopPet-v1.1.0-linux-x86_64.tar.gz`，解压后运行 `DesktopPet`。

程序本体不自带语音模型和 ffmpeg。打开主界面右上角的**下载配置**，
勾选需要的内容后点「下载所选」：

| 可选部件 | 用途 | 大小 |
| --- | --- | --- |
| 语音运行时与依赖 | 让桌宠能说话（独立 venv，不影响系统 Python） | 约 3 GB（含 PyTorch） |
| 内置音色模型 | 用 9 种内置音色直接朗读 | 约 1–2 GB |
| 音色克隆模型 | 上传一段参考音频，克隆成自己的声音 | 约 1–2 GB |
| 音频转换（ffmpeg） | 参考音频/播报格式转换 | 40–90 MB |
| GPU 加速（CUDA） | 需要 NVIDIA 显卡和驱动，语音推理更快 | 约 2.5 GB |

对话框会自动检测本机已有项（✓/✗）。Windows 上还有「Defender 排除项」，
一键把数据目录加入白名单，避免首次加载时被杀毒软件反复扫描。

## 从源码运行

需要：Python 3.10+、一张白底图、能正常显示的桌面环境。

```bash
# 1. 安装依赖
pip install PyQt6 opencv-python pillow numpy matplotlib pymatting

# 2. 启动界面
python3 desktop_pet/launch.py

# 3. 在界面里：选图 → 框住主体 → 保存 →「生成素材并启动桌宠」
```

眼睛和头发可以跳过。不标也能生成桌宠，只是不会眨眼、不会飘发。
想跟着截图一步步做，看 [桌宠生成指南](desktop-pet-guide.md)。

## 它会帮你做什么

| 步骤 | 你只需要 |
| --- | --- |
| 抠图 | 选一张白底图 |
| 去白边 | 拖动「裁剪框」框住主体 |
| 眨眼 | 在眼睛位置画几个小框（可选） |
| 生成 | 点「生成素材并启动桌宠」 |

生成后，桌宠会：

- 呼吸、轻微摇摆；
- 眨眼、视线跟随鼠标；
- 有头发 / 衣物分层时轻轻飘动；
- 不同图片生成的多只桌宠可以同时放在桌面上。

## 第一次用，怎么选图

- 优先用**纯白背景**、主体完整、光线均匀的图。
- 背景不是白的，先看 [素材准备说明](docs/ASSETS.md)。
- 边缘有发丝、毛绒，可以装 `pymatting`（上面的安装命令已包含）。
- 仓库里**不带**现成桌宠素材，需要你用自己的图，原因见 [docs/ASSETS.md](docs/ASSETS.md)。

## 常见问题

**必须白底吗？**
白底最省事。复杂背景可先用 `Punctuation_selection_of_images/image_assist.py` 处理，或换成白底图。

**不会标眼睛怎么办？**
跳过即可。眼睛框只影响眨眼和视线方向，不影响桌宠能不能动。

**支持 Windows 吗？**
支持，提供免安装压缩包。语音链路依赖「下载配置」里安装的独立运行时；
有 NVIDIA 显卡时建议勾选 GPU 加速，否则会回退 CPU 推理，首次加载明显更慢。

**语音在哪开？**
先在「下载配置」装好语音运行时和至少一个音色模型，再在桌宠右键菜单 →
语音里选择音色。模型常驻子进程，第一次加载较慢，之后直接复用。

**生成的文件存在哪？**
Linux/macOS：`~/.local/share/desktop_pet`；Windows：`%USERPROFILE%\.local\share\desktop_pet`。
原图在 `source/`，素材在 `assets/`，删除请用界面里的「桌宠空间」。

**会联网或上传我的图片吗？**
默认不会。只有你主动开启 AI 对话并配置接口后，才会把对话发到你配置的服务。

**AI 对话、语音、开会、MCP 怎么开？**
这些默认关闭，配置项和注意事项都在 [完整使用说明](docs/USAGE.md) 里。

**怎么删除桌宠或素材？**
在界面「桌宠空间」里删除，会先移入回收箱；清空回收箱后素材才永久删除。

## 项目结构

```
desktop_pet/
├── launch.py         一键启动（图形界面）
├── ui_app.py         主界面
├── cutout_to_pet.py  抠图与素材生成
├── pet_window.py     桌宠窗口
├── tts_adapter.py    语音子进程协议（可选）
├── tts_install.py    语音运行时/模型下载（可选）
└── ffmpeg_install.py ffmpeg 下载（可选）

~/.local/share/desktop_pet/   运行时数据（不入库）
├── source/                   你的原图
├── assets/                   生成的素材
├── models/                   语音模型
└── qwen3tts-venv/            语音专用 Python 环境
```

## 想深入一点

- [完整使用说明](docs/USAGE.md)：界面每一项、配置、AI / 语音 / MCP、边界与限制
- [桌宠生成指南](desktop-pet-guide.md)：图文步骤
- [素材准备](docs/ASSETS.md)：白底、发丝、复杂背景
- [第三方依赖与模型权重](THIRD_PARTY_NOTICES.md)
- [许可证](LICENSE)：代码 MIT，素材由使用者自备

## 许可

代码以 MIT 许可发布。桌宠素材、字体、模型权重请自行确认版权；详见
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。