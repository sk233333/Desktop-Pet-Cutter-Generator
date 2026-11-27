# 第三方组件与许可声明

本仓库的 **MIT 许可只覆盖本项目自己写的源码**（`desktop_pet/`、`tools/`、`tests/`、`Punctuation_selection_of_images/*.py` 等）。下面三类内容不适用 MIT。

## 一、运行时依赖（由使用者自行安装，遵守各自条款）

| 组件 | 许可 | 说明 |
|---|---|---|
| PyQt6 | GPL-3.0 或商业许可（Riverbank） | 若你的分发方式与 GPL 不兼容，需向 Riverbank 购买商业许可 |
| OpenCV（`opencv-python`） | Apache-2.0 | |
| NumPy | BSD-3-Clause | |
| Pillow | MIT-CMU（HPND） | |
| matplotlib | PSF 系许可 | 仅 `launch.py` 标注流程使用 |
| pytest | MIT | 仅开发/CI |

这些组件不随本仓库分发，安装即表示你接受其许可；把它们与本项目一起打包分发时，需同时满足各自的署名与再分发要求。

## 二、可选链路与模型权重（不随仓库分发）

以下内容属于**可选**能力，仓库不打包，需要时自行下载并遵守上游许可：

- **SAM 2.1 权重**（`sam2.1_hiera_small.pt`）：以 Meta 上游仓库许可为准，使用前请自行核对是否允许你的使用场景。
- **YOLOv8 权重**（`yolov8n.pt`）：Ultralytics，**AGPL-3.0 或商业许可**。AGPL 具有传染性，若你把包含该权重的程序对外提供服务或分发，需遵守 AGPL 或购买商业许可。
- **RIFE / 中间帧模型、词表等**：如后续接入，同样遵循上游许可，本项目不做转授权。

`Punctuation_selection_of_images/image_assist.py` 在使用时会尝试下载缺失的权重；是否运行该链路由使用者决定。

> 历史说明：tag `v0.1` 的树里仍包含 `sam2.1_hiera_small.pt` 与 `yolov8n.pt`；之后的提交已将其移出索引。它们同样**不受 MIT 约束**，使用须遵守上表条款。

## 三、图像素材（用户自备，用户自负版权）

仓库不含手办 / 盲盒 / 3D 渲染素材，包括源图、mask、眼眶标注与生成产物。clone 后相关目录为空，需自行创建并放入素材，见 [docs/ASSETS.md](ASSETS.md)。

`desktop_pet/ui_assets/chevron_down.png`（24×24）由本项目自绘，随代码以 MIT 许可发布，不依赖外部图标库。

## 四、上游参考

项目设计与部分约定参考了 Anime2.5DRig、Petra、PachiPakuGen 等项目的公开思路，这些项目多为 MIT 系许可；本仓库未复制其代码。

## 五、设计参照（只读人设卡）

`desktop_pet/persona_card.py` 与 `desktop_pet/persona.example.json` 在**概念层面**
参照了以下公开项目 / 规范，**未复制其代码、资源或数据**，也未因此新增任何依赖：

| 参照 | 借用的内容 | 许可 |
|---|---|---|
| wimipet-agent | 每只角色一个目录、`persona/<id>.json` 人设文件的**目录约定** | GPL-3.0；**若复制其代码则需按 GPL 处理，本仓库未复制** |
| Character Card V3 规范 | 角色卡「规格字段 + 规格版本 + 名字 + 描述 / 人格 + 示例对话」的**概念与字段命名** | 规范文本，未附带代码；具体条款**未核对** |
| code-abyss Persona Voice Card v1.0 | 全字段 **enum 或长度受限**、`additionalProperties: false`（封闭白名单）的**校验思路** | **未核对**，不默认 MIT |
| chat-to-persona | 把口吻量化成可断言数字（句长 / 标点 / emoji 频率）的**思路** | **未核对** |

本项目实现与上述项目相互独立：字段白名单、校验失败回默认口吻、只读不写盘、
独立开关等行为均在本仓库自行实现与测试（`tests/test_persona_card.py`）。
若后续确需引入其中任一项目的代码或数据，须先核对其许可并在此处更新署名与条款。
