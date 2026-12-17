# DataAgent

DataAgent 可以在本地分析表格、核对业务口径、追溯每个数字的来源。你可以直接打开工作台，也可以在脚本或自己的应用里调用数据处理能力。

**[DataAgent 产品与交互设计 · Figma](https://www.figma.com/design/X41Kfjm3yrrOMY65WvXacA/DataAgent?node-id=6-2)**　·　[工作簿探索交互图](https://www.figma.com/design/X41Kfjm3yrrOMY65WvXacA/DataAgent?node-id=40-276)　·　[SkyLive 交互图](https://www.figma.com/design/X41Kfjm3yrrOMY65WvXacA/DataAgent?node-id=6-3)　·　[播放原型](https://www.figma.com/proto/X41Kfjm3yrrOMY65WvXacA/DataAgent?page-id=2%3A2&node-id=5-13&starting-point-node-id=5%3A13&scaling=scale-down&content-scaling=fixed)

所有模块的设计稿和原型统一维护在这份 Figma 文件中。新增模块时，在同一文件内新建页面并更新「00 · 设计索引与交互图」。SkyLive 原型使用合成订单演示选区追问、语音输入和预览确认，语音与模型反馈均为模拟。

| 你想做什么 | 选择 | 从哪里开始 |
| --- | --- | --- |
| 导入订单、用中文提问、查看图表和明细 | **App** · 浏览器工作台 | [启动与部署指南](standard/README.md) |
| 将数据处理、分析或校验放进脚本，读取 JSON 结果 | **CLI** · 命令行 | [命令与参数](packages/capabilities/dataagent-cli/skills/dataagent-cli/SKILL.md) |
| 在自己的应用里单独使用字段探查、查询、复算或图表 | **Plugin** · 可复用插件 | [插件索引](standard/index.json) · [完整调用示例](standard/examples/other-app.mjs) |

下面的源码示例从仓库根目录运行，三个入口可以分别使用。

## App · 分析一份订单表

如果已有 `dataagent/standard` 离线包（`kind = "app"`），可在 Apple Silicon Mac 上解压后双击 **`DataAgent.command`**。也可以在解压目录运行 `./install.sh` 自检，再运行 `./start.sh --open --port 0`。[离线包说明](standard/distribution/USAGE.md)

**从源码启动**需要 Git、uv、AgentCPM OS CLI（`cpmos`）和 Studio 私仓读取权限。首次运行会下载依赖，并在浏览器中打开本机工作台。

```sh
./standard/start --open --port 0
```

1. 新工作区自带 [1,728 条合成订单](standard/samples/orders.csv)，无需模型密钥。打开「分析本季度各区域营收及环比变化」，应看到第三季度营收 **8,436,758 元**，环比增长 **22.45%**。
2. 追问「改为按渠道分组」。点「采用结果」后，用「明细」检查订单，点「SQL」查看查询和参数。换用自己的数据时，点「导入数据」选择 CSV、Excel、JSON 或 SQLite 文件。可以直接上传整本 Excel，在[工作簿探索](standard/README.md#探索-excel-工作簿)中让 AI 检查表间关系、推荐分析范围和核对重复合计，确认后分别保存各个区域。
3. 使用 OpenAI 或兼容服务时，在左下角[设置 → 模型 API](standard/README.md#在设置页配置模型)填写 Base URL、API Key、Model 和 Thinking Effort。可先选「模型默认」，测试连接后保存。支持 Chat Completions 和 Responses。勾选「使用模型」后，工作台将本次问题和字段结构发给模型，待你确认计划后在本地执行。
4. 点右上角 **SkyLive**，展开图表右下方的浮标，输入「哪个区域营收最高？」。点「追问华东」按渠道预览，确认后再采用。连续语音在左下角「设置 → 实时语音」单独接入，见 [SkyLive 使用指南](standard/README.md#启动-skylive-实时协作) 和 [DGX Spark 自部署接入](standard/README.md#使用自部署的-minicpm-o-45)。

<details>
<summary>查看工作台和 Studio 抽屉截图</summary>

![工作台左侧展示提问与追问，右侧展示六个区域的季度营收及环比](docs/dataagent-盘点材料/standard/studio-workbench.png)

点对话里的「各区域营收」结果卡，在 [Studio 抽屉](docs/dataagent-盘点材料/standard/studio-drawer.png)里查看华东的数值和分析依据。采用追问结果后，可以在[结果画布](docs/dataagent-盘点材料/standard/studio-map.png)并排查看两次分析。

</details>

## CLI · 在脚本里处理数据

在刚克隆的仓库中，用 **uv 和 Python 3.12** 就能列出数据层命令、合并重复的订单条件。首次运行会安装依赖。

```sh
uv run --frozen --python 3.12 --project packages/capabilities/dataagent-data \
  python -m dataagent_data.interfaces.cli list

uv run --frozen --python 3.12 --project packages/capabilities/dataagent-data \
  python -m dataagent_data.interfaces.cli run normalize_precondition_references \
  --set-json 'conditions=[
    {"condition_id":"a","text":"订单已支付"},
    {"condition_id":"b","text":" 订单已支付 "}
  ]'
```

第二条命令返回 JSON。看到 `"status": "ok"` 和 `"mapping": {"b": "a"}`，表示条件 `b` 已合并到 `a`。脚本可读取 `data` 获取结果，或按 `result_path` 打开完整记录。

如果 **Mint 项目**已安装 `dataagent/cli` 和对应的能力包，请在该项目根目录运行以下命令。前两行生成统一入口并准备环境，之后按已安装的层选择命令。

```sh
./.mint/packages/dataagent/cli@*/bin/dataagent link
./dataagent setup

./dataagent data list   # 文件解析、字段画像和业务规则
./dataagent app list    # 指标绑定、SQL 和报告
./dataagent gov list    # 访问判定和结果校验
```

要执行上面的去重操作，用 `./dataagent data run` 替换 `python -m dataagent_data.interfaces.cli run`，保留操作名和参数。这里的 `app` 是命令行的应用层，浏览器工作台由 `./standard/start` 启动。[CLI 环境准备与诊断](packages/capabilities/dataagent-cli/README.md)

## Plugin · 给自己的应用加一项能力

四个 JavaScript 插件（`kind = "plugin"`）均可独立使用。宿主应用负责数据读取、权限检查和查询执行。

| 插件 | 工具名 | 输入 → 输出 |
| --- | --- | --- |
| [dataagent/profile](standard/plugins/profile/) | `data_profile` | 一列数据 → 类型、缺失数、不同值数量和样例 |
| [dataagent/query](standard/plugins/query/) | `data_query` | 字段清单和分析计划 → 只读 SQLite 查询及绑定参数 |
| [dataagent/validate](standard/plugins/validate/) | `data_validate` | 明细、汇总方式和待核对的数值 → 复算结果及是否一致 |
| [dataagent/visualize](standard/plugins/visualize/) | `data_visualize` | 标签、数值和图表类型 → 数据点与坐标范围 |

使用 **Node.js 22.12 或更高版本**可以直接调用插件。下面用带前导零的订单编号检查类型识别，无需启动 App 或安装 Mint。

```sh
node --input-type=module - <<'JS'
import { run as profile } from './standard/plugins/profile/dist/index.js'
const { kind, rows, missing, distinct } = profile({ values: ['001', '001', '002', null] })
console.log({ kind, rows, missing, distinct })
JS
```

预期输出为 `{ kind: 'text', rows: 4, missing: 1, distinct: 2 }`。执行 `node standard/examples/other-app.mjs` 可查看四个插件如何配合，输出的柱状图数据中 A 组得分为 15。

要在 **Mint 项目**中单独安装字段探查插件，先将 `DATAAGENT_REPO` 设为本仓库的绝对路径，再到已信任的宿主项目根目录执行以下命令。

```sh
mkdir -p vendor/dataagent
cp -R "$DATAAGENT_REPO/standard/plugins/profile" vendor/dataagent/
mint --offline add ./vendor/dataagent/profile
```

安装后，宿主可通过 Mint Host 调用 `data_profile`，输入为 `{"values":["001","001","002",null]}`。[独立安装与调用测试](standard/tests/test_distribution.py)

## 开发与参考

[产品架构与分工](docs/dataagent/22%20DataAgent%20标准应用与插件复用.md) · [项目文档](docs/dataagent/README.md) · [验证记录](docs/dataagent-盘点材料/standard/README.md) · [开发约定](AGENTS.md)

<details>
<summary>仓库结构与能力包</summary>

狭义 DataAgent 负责单次问答和分析。广义 DataAgent 持续维护数据语义、业务对象、质量规则和评测资产。FDE Agent 在这些能力上完成现场接入、操作审批与交付。详见[术语与总览](docs/dataagent/00%20术语与总览.md)。

在 AgentOS 宿主中，仓库挂载于 `domains/dataagent/`。本页插件示例用 `mint 0.1.60` 和标准版 Mint Host 验证。上游源码核对基线为 `agent-kernel@cdac61a44bc0be3a1b7390477fbe876ab823d8e4`，应用实际依赖见[组件锁](standard/components.lock.json)和 [Mint 锁文件](standard/mint.lock)。

### 布局

```text
standard/                            独立 App、示例数据和四个 JS 插件
packages/capabilities/dataagent-*/   能力包（见下表）
docs/research/dataagent-2026-11-03/  当前设计、方案、实施与评审记录、Catalog、tools/build.py
docs/research/dataagent-*/           调研与历史版本
docs/research/fde-agent-2026-11-02/  FDE Agent 基础模块
docs/design/dataagent-*-v0.1/        历史设计
workspace/                           本地运行数据（Git 忽略），benchmark 原始数据在 workspace/benchmark-data/
```

### 能力包

| 包 | 类型 | 内容 | 方案 |
| --- | --- | --- | --- |
| `dataagent-contracts` | Python 库 | 第 0 层契约类型（pydantic）与生成的 JSON Schema | 05 |
| `dataagent-runtime` | Python 库 | 三层共用的 `invoke`、注册表、存储端口与适配器、`InferencePort`、DA12.1 复检钩子 | 08 §2 |
| `dataagent-data` | Mint bundle | 提供 32 项数据层基础操作及 MCP 与 CLI 入口 | 06 |
| `dataagent-application` | Mint bundle | 执行应用层 S0 13 项原子 | 07 |
| `dataagent-governance` | Mint bundle | 评测与治理层 S0 6 项原子 | 08 |
| `dataagent-cli` | Mint bundle | 统一 `dataagent` CLI 分发器 | 12 |
| `dataagent-ocr` | Python 库 + CLI + SKILL | 对接兼容 OpenAI 的端点、本地引擎与自定义 worker，支持质量监测与重选 | 13 |
| `dataagent-s0` | Mint preset | 组合三个 bundle 与 CLI 的 S0 工作区 | 08 §8 |
| `dataagent-intake` | Mint preset | 组合本地数据源接入、工作台、命令行和运维能力 | [预设清单](packages/capabilities/dataagent-intake/mint.toml) |
| `dataagent-workbench` | Mint bundle | 多源接入和业务对象映射工作台 | [使用说明](packages/capabilities/dataagent-workbench/README.md) |
| `dataagent-ontology` | Python 库 | 业务对象和关系的定义与校验 | [源码](packages/capabilities/dataagent-ontology/) |
| `dataagent-operations` | Mint bundle | 本地 API 探查与可恢复的工作流 | [使用说明](packages/capabilities/dataagent-operations/README.md) |
| `dataagent-scenarios` | 仅测试 | 跨层链路与端到端场景测试 | 08 §8 |

</details>

<details>
<summary>设计、实施方案与评审记录</summary>

### 设计（Pluggable DataAgent）

| 文档 | 内容 | 飞书 |
| --- | --- | --- |
| [目录与同步说明](docs/research/dataagent-2026-11-03/README.md) | 文件表、生成与同步命令、冻结位置、修订项 | — |
| [总规划](docs/research/dataagent-2026-11-03/00-pluggable-dataagent.md) | 定义、平台对接待决 P1–P7、跨层契约、18 个模块 / 141 个能力组 / 458 项原子、切片 S0–S2、唯一归属 | [总规划](https://modelbest.feishu.cn/docx/TlN4dygs9oJR3Qx1FaictiPEn3c) |
| [数据层](docs/research/dataagent-2026-11-03/01-data-layer.md) | DA01–DA04、DA13 | [数据层](https://modelbest.feishu.cn/docx/NXe7dMEEQoJ5wqxcPsRczoebn4d) |
| [执行应用层](docs/research/dataagent-2026-11-03/02-application-layer.md) | DA05–DA10 | [执行应用层](https://modelbest.feishu.cn/docx/ReDXdJzLWoihZDxqaO0clUxInKf) |
| [评测与治理层](docs/research/dataagent-2026-11-03/03-governance-layer.md) | DA11–DA12 | [评测与治理层](https://modelbest.feishu.cn/docx/QwN4dFvdroH7X3xI3Eycnkbon3b) |
| [持续运行与 FDE 交付](docs/research/dataagent-2026-11-03/04-operations-fde-layer.md) | DA14–DA18（FDE 扩展） | [持续运行与 FDE 交付](https://modelbest.feishu.cn/docx/NqS0dcV0CoaatHxJTTFc7amnnke) |
| [dataagent-contracts](docs/research/dataagent-2026-11-03/05-contracts.md) | 第 0 层应用级能力协议：内核映射、准入与版本规则、S0 类型与字段 | [契约](https://modelbest.feishu.cn/docx/VavsdOWFeoLBFrxOt9JcjAsInDe) |
| [总 Catalog](docs/research/dataagent-2026-11-03/catalog/atomic-capability-catalog.json) | 458 项原子的编号、operation、源码文件、切片、S0 闭环族 | [多维表格](https://modelbest.feishu.cn/base/AjY0bNRutawmZ0s62MZcUSmQn4f) |
| [FDE Agent 六个基础模块](docs/research/fde-agent-2026-11-02/README.md) | 环境接入、动作本体、动作契约、委托与审批、现场上下文、证据与验收 | — |

### 实施方案与记录

| 文档 | 内容 |
| --- | --- |
| [数据层建设方案](docs/research/dataagent-2026-11-03/06-data-layer-build-plan.md) | S0 数据层 32 项与契约包 core；§12 为实施与评审记录索引；附录 A 内核组件事件接口提案（[飞书](https://modelbest.feishu.cn/docx/NvOsd04lAoZk60xY2Kpc4SrYnwf)） |
| [数据层实施记录](docs/research/dataagent-2026-11-03/06-data-layer-build/) | 各轮修复（`rN-fixes.md`）、评审（`rN-review.md`）、优化方案（`rN-plan.md`） |
| [执行应用层建设方案](docs/research/dataagent-2026-11-03/07-application-layer-build-plan.md) | 执行应用层非 FDE 110 项：S0 13 项、按需 90 项、S1 7 项 |
| [执行应用层实施记录](docs/research/dataagent-2026-11-03/07-application-layer-build/) | 评审（`rN-review.md`）与修复记录、复现脚本 |
| [评测与治理层建设方案](docs/research/dataagent-2026-11-03/08-governance-layer-build-plan.md) | 评测与治理层非 FDE 54 项：S0 6 项；运行时访问复检与外发检查；S0 Preset |
| [评测与治理层实施记录](docs/research/dataagent-2026-11-03/08-governance-layer-build/) | 评审与修复记录、复现脚本；含 `dataagent-runtime`、S0 组合与跨包共性问题 |
| [07/08 可行性评审](docs/research/dataagent-2026-11-03/archive/07-08-feasibility-review-2026-11-04.md) | 07、08 方案的技术可行性与 S0 接缝缺口 |
| [W0 接缝规格](docs/research/dataagent-2026-11-03/w0-seam-specifications.md) | S0 跨层接缝（codec、表与文档引用等）六项规格与两族样例 |
| [能力效果监控与 Benchmark](docs/research/dataagent-2026-11-03/09-benchmark-plan.md) | 需长期监控的 15 个核心模块、参考 benchmark、监控指标 |
| [评测任务目录](docs/research/dataagent-2026-11-03/09-benchmark/README.md) | 任务卡、评测集账本、轮次与基线、门槛与趋势看板、校验工具 |
| [S0 阶段报告](docs/research/dataagent-2026-11-03/archive/11-s0-stage-report.md) | 整体进展与阻断项；Mint 本地安装与端到端测试流程；51 个 S0 原子的测试方法 |
| [Mint 内 Agent 的 DataAgent CLI 调研](docs/research/dataagent-2026-11-03/archive/12-unified-cli-research.md) | Agent 自装与经 `dataagent` CLI 调用能力：Mint 机制、通道对比、包与命令设计、对 Mint 的诉求 |
| [统一 CLI 建设方案](docs/research/dataagent-2026-11-03/12-unified-cli-build-plan.md) | `dataagent-cli` 实施方案与 `12-cli-build/` 记录索引 |
| [OCR 组件方案](docs/research/dataagent-2026-11-03/13-ocr-component-plan.md) | `dataagent-ocr`：提供方类型、固定与重选规则、凭据、外发、依赖型引擎安装、数据层接入；记录在 `13-ocr-build/` |

</details>

<details>
<summary>调研与历史版本</summary>

### 调研

| 文档 | 内容 |
| --- | --- |
| [DataAgent 调研与 MintHub 落地方案 · 2026-10-30](docs/research/dataagent-2026-10-30/README.md) | 市场地图、能力拆解、benchmark 与评测、MintHub bundle/preset/app 设计、路线图 |
| [DataAgent 竞品与模块技术调研 · 2026-10-31](docs/research/dataagent-landscape-2026-10-31/README.md) | 十一个代表产品、dbt AI 增补、dbt/Ossie 语义层、八模块技术、X 与部署案例、应用难点与建设判断 |
| [自适应检索调研 · 2026-10-31](docs/research/dataagent-retrieval-2026-10-31/README.md) | 检索充分性与停止、行业实践、方法与论文、代码模式 |
| [线上 Pluggable DataAgent 评估 · 2026-11-02](docs/research/dataagent-2026-11-02/online-r1024-review.md) | 飞书 r1024 的优劣势、问题清单与修订 R1–R8 |

### 历史版本（不作为当前基线）

| 文档 | 内容 | 被替代为 |
| --- | --- | --- |
| [DataAgent 模块能力草案 · 2026-11-01](docs/research/dataagent-2026-11-01/00-module-capability-draft.md) | 狭义/广义 DataAgent 边界、12 个一级模块、72 个二级能力 | 总规划 |
| [DataAgent 原子能力简稿 · 2026-11-01](docs/research/dataagent-2026-11-01/02-atomic-capabilities-revised.md) | 三级能力划分：规整/不规则 Excel、分类检索、多后端 sql_execute、血缘 | 总规划 |
| [Pluggable DataAgent 本地 spec · 2026-11-02](docs/research/dataagent-2026-11-02/spec/) | 基于 r953 的本地实现设计与决策 D1–D12 | 01–05、06–08 |
| [DataAgent 数据层接口与代码结构草案 · v0.1](docs/design/dataagent-data-layer-v0.1/README.md) | 51 个能力组、160 项原子（基线 r1022） | 数据层 |
| [DataAgent 分层设计总导航 · v0.1](docs/design/dataagent-design-v0.1/README.md) | 18 个模块、434 项原子（基线 r1022） | 总规划与 01–04 |
| [v0.2 冻结](docs/research/dataagent-2026-11-02/sources/freeze-v0.2-2026-11-03/) | 飞书六篇导出、总 Catalog 全部记录、`manifest.json` | — |

</details>
