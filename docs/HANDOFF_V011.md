# v0.1.1 清单（排期文档，不产代码）

> 本文是排期与约束，**不产代码**：只做排期与边界登记，不改状态表、不升 schema。
> 起草基线：`origin/main` 以 `git log` 为准；测试数以 `pytest -q` 为准（本文不写死）。
> `tag v0.1` = `fe5d76f` → commit `b03cdb7`，不动。
> 前置：② 嘴型 overlay T-M1 ~ T-M6 已结案，见 `docs/HANDOFF_MOUTH_OVERLAY.md`。

## 0. 三类性质，不平铺成同级任务

| 档 | 内容性质 | 是否占 v0.1.1 实现位 |
|---|---|---|
| A 人工作业 | 真素材 + 人眼 | 否，与代码并行 |
| B 先定边界 | 涉及状态表 / 新链路，先出边界文档与断言 | 否，先定边界再谈实现 |
| C 工程维护 | 小、可批量、每项单 commit | 是 |
| D 全程约束 | 「不许破」，不是任务 | — |
| 已否决 | 不做，也不要被下一个人捡回来 | — |
| 外部配额（可选） | 平台侧，非发版阻塞 | 否 |

## 1. A 档：人工作业（零代码）

| # | 事项 | 完成标准 | 状态 |
|---|---|---|---|
| A-1 | Issue #1：`3b3d…` / `d37e…` 逐张点清角色真眼，再补 socket | `parts[].eye_index` 全指向角色真眼；`active_eyes` 不再为 0；挂件眼不参与眨眼/视线。**禁止按「前 4 只」批量** | 待人工 |
| A-2 | Issue #2：三张新补 mask 的窄侧位移看图（`3c1e…` / `9991…` / `da90…_preview_pet`） | 「往窄侧移到上限时虹膜不压到上睑线」；不通过则**逐 SKU 降 `amp`**，不改全局 | 待人工 |
| A-3 | 25° 阈值标定：`SWAY_AXIS_PARALLEL_DEG` | 用垂发 / 衣摆各一张真实素材标定，记录素材与结论；结论进 `docs/HANDOFF_SWAY.md` | 待人工 |
| A-4 | `desktop_pet/ui_assets/chevron_down.png` 自绘替换（24×24） | 去掉 `THIRD_PARTY_NOTICES.md` 中「如来自其他图标库」的不确定项 | 待人工 |

## 2. B 档：先定边界、不立刻开代码

> 每条都必须单独立边界文档、单独立断言；**不按收尾估工**。
> B-1 与 B-2 必须拆开：前者产数据，后者动状态表。

| # | 事项 | 先定的边界 | 状态 |
|---|---|---|---|
| B-1 | 配置期补微笑（产贴片 / 产数据） | 只产数据，**不改 `ExprBank.STATES`、不加 `smile` 状态**；产出格式与存放位置先定；不改变运行时词表（C-M13 同口径） | 已实现 / 已接线（PetWindow） |
| B-2 | `smile` 独立状态 | 动 `STATES` + `smile → half` 别名表，直接撞 C-A8 / C-M13；需先单独出边界文档并显式授权，方可改动 `ExprBank.STATES` 与 `smile → half` 别名表；在此之前一律不动状态表，**不并入 B-1**。边界文档见 `docs/HANDOFF_SMILE_B2.md`（R1 已审 / R2 已授权） | 已实现 / 已接线（R2） |
| B-3 | 生成式候选 provider（配置期） | 默认零网络；候选只在配置期产出，不进运行时取帧；写 manifest 前必须过 `validate_manifest`。首期收窄为「AI 出候选、人确认、同一闸门落盘」，见 `docs/HANDOFF_AI_GENERATE.md` | 已实现（本地未 push） |
| B-4 | 说话驱动嘴型切档（接 A1 `chunk`） | 静态常驻 → 动态切档是另一条功能；只消费 A1 `chunk` 信号，不改 `arbiter` 通道矩阵；失败回静态 | 待拍板 |

> **B-1 落地口径（已实现 / 已接线）**：补全器 `expr.smile_geometry` 只产
> `items[].smile_geometry` + 独立覆盖层 `<stem>_smile.png`；B-1 本身不改
> `STATES` / 别名表 / `derive_allowed()` / 向导 `allowed` 提案。
> B-2 授权后 `runtime_consumer: "pet_window"`，PetWindow 在 `smile` 状态读该覆盖层。
>
> **B-2 落地口径（已实现 / 已接线）**：`STATES` 七态（`smile` 末尾）、
> `smile → half` 别名已拆；运行时词表含 `smile`；渲染走 PetWindow 独立覆盖层，
> **不烘焙 ExprBank 贴片**。`anim.py` / `arbiter.py` / workflow / manifest_io /
> schema 仍零字节；向导 `allowed` 提案继续排除 `smile`（proposal-only）。

## 3. C 档：工程维护（小、可批量，每项单 commit）

| # | 事项 | 验收 / 说明 | 状态 |
|---|---|---|---|
| C-1 | CI 固定 `ubuntu-24.04` + actions 升版 | **仅在确证是 runner 镜像问题后做**；未确证前不动 workflow（见 §7） | 待确证 |
| C-2 | matplotlib 懒加载 | 模块级零 import、零副作用（含 `CJK_FONT` / `rcParams`）；函数内按需导入。引用数不再写死，改前重新 grep，以提交时 raw 输出为准 | ✅ 已完成 |
| C-3 | payload 组装后小写 `json` 断言 | A1 已知增补；只补断言，不改 provider 行为 | ✅ 已完成 |
| C-4 | `dir: null` 显式写 vs 省略 key 等价断言 | 摆动参数 sidecar / manifest 各一条 | ✅ 已完成 |
| C-5 | `bias` UI 暴露 | 逐区域行内偏置，上下限与 `SWAY_RANGES` 同源；调参走 `masks_dirty=False` 只写 JSON；预览复用同一引擎就地更新；未新增 GUI 用例，skip 数保持 1 | ✅ 已完成 |
| C-6 | `test_pet_window_mouth.py` 唯一 skip 的处置 | 评估无 PyQt6 的 headless 拆分；默认接受该 skip，**不为测试新增 CI 依赖** | ✅ 已完成（仅补 skip 理由） |

> **C-1 确证条件**：某次 push 的 run 变红、且同 commit 干净 venv 五包全绿 → 判为 runner 镜像/依赖，再动 C-1；否则只记录 annotation，不改 workflow。

## 4. D 档：全程约束（「不许破」，不是任务）

- 默认零网络、零权重；clone 体积维持 40M 量级。
- `tag v0.1` 不动。
- `docs/images/` 是唯一未跟踪目录，不入库。
- CI 以干净 venv 五包 + `MPLBACKEND=Agg` 复现。
- `pytest | tee` 的 `pipefail` 与 `$GITHUB_STEP_SUMMARY` 不回退。
- `arbiter.py`、`anim.py`、`ExprBank.STATES`、`smile → half` 别名表零字节。
- 每步单独可回滚；纯 docs 与 feat 分开推。

## 5. 已否决（不做，不要捡回来）

| 事项 | 原因 |
|---|---|
| `partial_text` 二次绘制跳过 | 上轮明确「别为此加状态」；否决项，不是待办 |
| 给 `arbiter` 加 `agent: 2` 源 | 状态源与矩阵已收敛，不新增通道/源 |
| 首期同步 `ui_app.PetPreview` | Q4 已显式接受差异，不写「已统一」 |
| 把模型权重请回仓库 | 历史已改写；权重外置 |
| 未确证镜像问题前预防性改 workflow | 先排查，不预改 |
| 按「前 4 只」批量补 socket | 会把挂件眼当真眼，必须逐张点清 |
| 不把修订号 / `amp` / `dir` 纳入 `_pet_key`；保留 `apply_params` 就地更新（P1-8） | 会退回重建卡顿；否决项，不是待办 |

## 6. 外部配额（可选）

- GitHub 端 182MB LFS 孤对象：外部配额问题，找 support 清理；**非发版阻塞**，不作为 v0.1.1 任务。单独记录，避免有人反复「清一次」。

## 7. 口径

- 测试数：以 `pytest -q` 的实际输出为准，不写死。
- commit hash：以 `git log` 为准，不写死。
- 编号断言核对：`pytest -q` 通过时只打点，请用 `pytest --collect-only -q` 点名。
- `4e10451` 页面 `failure` 与 run #16 `Success` 的差：按「页面缓存/加载错误 → runner 镜像 → 依赖边界」排查；两条 annotation（Node 20 被 Node 24 强跑、`ubuntu-latest` 迁 Ubuntu 26）照实记录。
- C-1 的 `ubuntu-24.04` 等，确证是镜像问题再做。

## 8. 状态总览

| 项 | 状态 |
|---|---|
| A-1 ~ A-4 人工作业 | 部分完成（A-1 已修数据、A-2/A-3 已预检、A-4 已替换；见 §9） |
| B-1 配置期微笑几何 | 已实现 / 已接线（PetWindow） |
| B-2 smile 独立状态 | 已实现 / 已接线（R2） |
| B-3 配置期 AI 候选 provider | 已实现（本地未 push，见 `HANDOFF_AI_GENERATE.md`） |
| B-4 说话驱动嘴型切档 | 待拍板 / 未实现 |
| C-1 镜像相关 | 待确证 |
| C 档工程维护 | C-1 待确证；C-2 ✅；C-3、C-4、C-5、C-6 ✅ |
| D 全程约束 | 生效 |
| 已否决 | 保持不做 |
| 外部配额 | 可选，非阻塞 |

## 9. R4 标定记录（2026-11-21，基线 1cfa1d7）

> 只做人工/数据标定，不改业务代码；`anim.py` 未动。
> 指标以 `pytest -q` 与 `git log` 为准，本文不写死测试数 / hash。

### 9.1 A-1 真眼

- `3b3d…`：原 6 个眼框，仅前 2 个是角色真眼；后 4 个是右肩黑色挂件（2 个）和左下角挂件/灯（2 个）。
- `d37e…`：原 4 个眼框，仅前 2 个是角色真眼；后 2 个是右肩挂件眼。
- 已从 `source/custom/<stem>_eyes.json`、`_blink.json` 与
  `assets/custom/manifest.json` 移除挂件眼；两眼统一 `g1`，眨眼只保留
  `g1` 一次。`validate_manifest` 返回 `(True, "ok")`。
- 结果：两 SKU 均 `eyes=2 / active=2 / decorative=0`。待人工在运行时复核
  眨眼与视线不落到挂件上。

### 9.2 A-2 窄侧位移

- `9991…`：自动判 `L1`，`amp=2.5px`；向上/下最大位移渲染后，整块眼区一起动，
  虹膜未单独越出上/下睑线。
- `da90…`：两眼均 `L1`，`amp=2.5px`；上/下最大位移同样未见虹膜越线。
- `3c1e…`：只有源图、mask 与眼框 JSON，没有生成资产 / 眼眶 mask；
  未生成前无法按运行时判，标 **未标定**，不据此改 `amp`。
- 本轮未改任何 `amp`，也未改全局参数。

### 9.3 A-3 25° 阈值

- `sway_axis()` 的夹角判定与 `SWAY_AXIS_PARALLEL_DEG=25` 机制已核对；
  垂发素材 `9991…` 与衣摆素材 `demo_pet_anime3…` 的逐区域方向数据可用。
  几何预检：24/24 发缕、6/6 衣摆的最近方向档与丝长夹角均 <25°，
  阈值会影响逐区域选择。
- 视觉标定需要在编辑器里把方向调到与丝长接近，再观察拉长/压缩；这一步
  依赖交互，本批只做机制预检。**25° 暂不改，结论标“待人工目测”**。
- 真改 `anim.py` 属保护项，需单独显式授权；本批零改动。

### 9.4 A-4 图标

- `desktop_pet/ui_assets/chevron_down.png` 已替换为项目自绘 24×24 箭头；
  `THIRD_PARTY_NOTICES.md` 的来源不确定项已改为“自绘、MIT”。

### 9.5 W5/W2 四图评测

参考 mask 为源目录手工 mask，比较前按内容包围盒对齐；因此 IoU/F1 衡量的是
“生成 alpha 与标注 mask 的一致性”，不是“mask 与真实物体”的正确性。

| 素材 | 特征 | 尺寸 | IoU | F1 | 软边占比 | 质检分 | 眼：真/活/装饰 | 返工分钟 |
|---|---|---|---|---|---|---|---|---|
| `3b3d…` | 装饰眼混 + 衣摆 | 288×503 | 0.9515 | 0.9752 | 0.9864 | 95.0 good | 2 / 2 / 0 | 未记录 |
| `d37e…` | 装饰眼混 + 垂发 | 322×512 | 0.9940 | 0.9970 | 0.9959 | 96.8 good | 2 / 2 / 0 | 未记录 |
| `9991…` | 垂发 + 窄侧 | 264×320 | 0.9729 | 0.9863 | 0.9871 | 95.4 good | 1 / 1 / 0 | 未记录 |
| `da90…` | 窄侧 + 大眼 | 509×508 | 0.9876 | 0.9937 | 0.9851 | 96.7 good | 2 / 2 / 0 | 未记录 |

- 四张图质检均为 `good`，没有白边 / 阴影 / 毛刺告警。
- 返工分钟数属历史批次，未计时，标“未记录”，不补造数字。
- 结论：当前 `cut_quality` 阈值与这四张图的人眼结论一致，**本轮不改阈值**。
