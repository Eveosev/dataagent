---
doc_id: dataagent-standard
title: 22 DataAgent 标准应用与插件复用
answers: DataAgent 怎样独立交付，其他应用怎样只复用数据能力
status: standard 分支本地验证，待人工体验
date: 2026-12-15
baseline: Eveosev/dataagent@1ebd9ca37cdf24f3cbca297a51eb43a7471ce02b
studio: Eveosev/agentcpm-studio@0420f468dcbbdde483c0598ef56e493ceecb5970
kernel: agent-kernel@f9ae1faf3020e6e1a782ef2938db7cf9da00af4a
---

# 22 DataAgent 标准应用与插件复用

**DataAgent 有两个使用入口。** 业务用户直接打开分析工作台。应用开发者可以从[本地索引](../../standard/index.json)中按需选择一个或多个插件。两个入口使用同一套查询与复算实现。

[运行与构建指南](../../standard/README.md) · [12 月 15 日 Claude Data 调研](https://chatgpt.com/share/6b20b457-a9a8-83ea-a6de-dd8887837fcc) · [原始诉求](附B%20原始诉求.md)

## 1. 五个方向如何分工

```mermaid
flowchart TB
    User["业务用户"] --> App["DataAgent 工作台 · app"]
    Other["其他应用"] --> Plugins
    App --> UI["Studio 本地 UI 包"]
    App --> Data["DataAgent 数据观测与口径管理"]
    Data --> Plugins["探查、查询、复算、图表 · plugin"]
    App --> FDE["FDE Harness 工作记录、证据、知识与交接"]
    App --> CPM["AgentCPM 运行时"]
    Plugins --> Host["Mint Host"]
    CPM --> Host
    Hub["MintHub / AgentCPM Hub"] -->|按锁恢复| CPM
    Ops["Ops"] -.->|建议接入成品自检与部署记录| App
```

| 方向 | 已落地的职责 | 复用边界 |
| --- | --- | --- |
| DataAgent | 读取数据快照、定义业务口径、执行分析、回查明细、积累评测 | 插件只处理调用方提供的结构化输入。宿主保管连接、数据和权限 |
| FDE Harness | 创建工作记录，观察字段清单，核验证据，沉淀、检索与采用字段知识 | 接收字段名、类型和统计量。业务规则保留在 DataAgent 的本地确认记录中 |
| Studio | 提供导航、搜索、工作区、抽屉、移动布局和基础样式 | 本地索引包独立版本化，DataAgent 维护业务页面与图表 |
| AgentCPM 与 Hub | 提供内核、插件宿主、可选模型调用、依赖恢复和成品校验 | 已使用 Hub 依赖，应用和四个插件尚未发布到 Hub |
| Ops | 建议消费成品、摘要和 `--check` 结果，负责现场部署、升级与回退 | 此分支只验证本机与容器运行。未连接 Ops 控制面 |

## 2. 从一个问题到可复用资产

1. **连接与探查。** 复用仓库已有文件和数据库探针。用户选择文件或 SQLite 表后保留来源版本、字段概况和原始记录锚点。整表无法完整读取时停止汇总。
2. **建立上下文。** FDE 对字段清单执行 `work_start → observe_import → work_assess → knowledge_record → handoff`。分析时复核交接物，再通过 `knowledge_recall → knowledge_resolve → knowledge_adopt` 固定使用的知识版本。文件级交接只覆盖这份清单。
3. **问数与澄清。** 本地规则可识别常见聚合、筛选、时间和追问。从「设置 → 模型 API」接入兼容 OpenAI 的模型服务。勾选「使用模型」后，将问题和字段结构发给模型生成计划，数据行留在本地。遇到歧义时展示编辑器，由用户确认字段和计算方式。
4. **执行与复核。** 查询插件生成分组、合计和明细三条只读 SQL，筛选值单独绑定。复核插件从明细复算合计，对照匹配行数和非空行数。左侧对话保留问题，右侧展示结果，画布可比较多次分析。
5. **确认与纠错。** 用户保存名称、单位、适用范围及回归预期。同名修改保留历史版本，撤销后停止复用。更新数据源时，即便结构相同，也要在新快照重跑和确认。
6. **交付。** HTML 和 CSV 面向业务读者。Knowledge Skill（来源和企业口径）与 Runbook Skill（可跨来源复用的分析步骤）可一起导出。知识包包含字段、筛选值和回归预期，不包含原始明细。输入文件内容不得作为操作指令执行。

## 3. 积木选择

| 选择 | 固定版本或来源 | 原因 |
| --- | --- | --- |
| Studio UI | `local/studio-ui@0.1.0`，见 [Studio 索引](https://github.com/Eveosev/agentcpm-studio/blob/0420f468dcbbdde483c0598ef56e493ceecb5970/packages/studio-ui/index.json) | Hub 尚无标准 UI 包。构建时按提交、索引摘要和文件摘要校验 |
| FDE Harness | `0.5.0rc2`，本地 wheel 摘要见 [组件锁](../../standard/components.lock.json) | 已有工作记录、证据链、知识与文件级交接实现 |
| 数据层 | `dataagent-data@0.1.0`、`dataagent-contracts@0.1.0` 等仓内包 | 复用探针和定位信息，避免维护两套文件解析实现 |
| AgentCPM | Core `0.1.84-std`、`agentcpm/loop-turn@0.3.3`、`iface/loop@0.1.4`、`mint/provider-openai@0.1.0` | 在本机实测兼容。更高内核版本触发本机签名检查，保留系统安全设置 |
| 其余运行槽位 | `agentcpm/store@0.1.2`、`session@0.1.4`、`context-assembly@0.1.11`、`authz-gate@0.1.11`、`env@0.1.1` | 共锁定 27 个平台包。Mac 与 Linux 独立保存目标二进制摘要 |
| 数据插件 | `dataagent/profile`、`query`、`validate`、`visualize` 均为 `0.1.0` | 保持无网络、无文件访问的纯计算边界，支持 Mint 工程和 ES 模块两种接入方式 |

源工程配方采用 `kind = "agent"`。冻结构建产生的 `manifest.json` 声明 `kind = "app"` 和目标平台，内部保留同名同版本源配方。成品增加独立启动器、Studio 资源、四个插件和离线 Python 环境后重算文件摘要及目录摘要，最后由 Mint 校验归档。

## 4. 代码与验证边界

以下 DataAgent 路径相对于 `standard/`。提交见文首。

| 实现 | 入口 |
| --- | --- |
| Studio 与结果画布 | `web/app.js:25`、`web/map.js:6` |
| 设置与模型连接 | `web/settings.js:55`、`dataagent_standard/webapp.py:190`、`dataagent_standard/model_settings.py:75`、`dataagent_standard/planner.py:220` |
| 数据观测与交接 | `dataagent_standard/intake.py:224`、`dataagent_standard/harness.py:60`、`dataagent_standard/harness.py:152` |
| 插件加载、计划与执行 | `dataagent_standard/plugins.py:29`、`dataagent_standard/workspace.py:256`、`dataagent_standard/analysis.py:216` |
| 确认、撤销、回归和导出 | `dataagent_standard/workspace.py:388`、`dataagent_standard/workspace.py:420`、`dataagent_standard/workspace.py:437`、`dataagent_standard/exports.py:104` |
| 独立打包与成品校验 | `tools/build.py:164`、`tools/build.py:191`、`tools/bundle.py:35` |
| 上游成品约束与目录哈希 | agent-kernel 的 `kernel/crates/mint-manifest/src/validate.rs:574`、`kernel/crates/mint-manifest/src/layout.rs:208`、`kernel/crates/mint-pack/src/archive.rs:167` |

[本地验证记录](../dataagent-盘点材料/standard/README.md)覆盖合成数据、离线成品、插件单独安装和浏览器操作。客户数据、外部模型效果、企业认证、生产并发与现场回退需分别验收。
