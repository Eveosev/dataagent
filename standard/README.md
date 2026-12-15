# DataAgent Standard

DataAgent 是一个可单独运行的数据分析工作台，使用 Studio 的导航、搜索、抽屉和移动布局。应用把字段探查、只读查询、结果复核和图表生成拆成了四个 Mint 插件。其他应用可以只装其中一个。

[应用与插件索引](index.json) · [架构与分工](../docs/dataagent/22%20DataAgent%20标准应用与插件复用.md) · [双结果画布](../docs/dataagent-盘点材料/standard/map.png) · [手机界面](../docs/dataagent-盘点材料/standard/phone.png)

![合成订单的季度营收分析](../docs/dataagent-盘点材料/standard/workbench.png)

## 1. 直接体验

### 已有离线成品

1. 核对随包 SHA-256 并解压到空目录。Mac 版适用于 Apple Silicon，Linux 版适用于 x86_64 + musl，可使用 Alpine 容器。
2. Mac 上双击 `DataAgent.command`。命令行可在解压目录运行 `./install.sh` 自检，然后用 `./start.sh --open --port 0` 打开浏览器。包内含 Studio、FDE、Mint Host、CPython 和依赖，无需安装开发工具。
3. 默认使用 `~/.dataagent-standard` 保存数据。新工作区随附 1,728 行合成订单。可通过 `--home <目录> --no-demo` 启动空工作区。按 Ctrl+C 停止。

### 从本分支运行

在完整的 DataAgent 仓库中执行以下命令。开发机需要 Git、uv、AgentCPM OS CLI 与 Studio 私仓读取权限。首次运行会拉取依赖。若使用 HTTPS 克隆 Studio，可设置 `STUDIO_REPOSITORY=https://github.com/Eveosev/agentcpm-studio.git`。

```sh
cd standard
./start --open --port 0
```

- `STUDIO_REPO` 可指定已包含固定提交的本地 Git 仓库。`STUDIO_UI_DIR` 可直接指向带 `index.json` 和 `web/` 的 UI 包。脚本按 [components.lock.json](components.lock.json) 校验索引和每个文件。
- `DATAAGENT_FDE_WHEEL` 指向锁定的 FDE Harness wheel。也可将该文件放在 `standard/.local/`，或使用开发机已有的 FDE 构建目录。缺少 wheel 时，源码可用于本地分析，界面会显示未启用 FDE。已绑定 FDE 的快照需要恢复原证据和运行环境才能继续分析。完整离线构建必须提供 wheel。
- `DATAAGENT_MINT_HOST` 可指定兼容的 Mint Host 绝对路径。默认使用项目锁定的标准内核。Linux 构建采用 [独立锁](mint.linux-amd64.lock)，保留对应平台的二进制摘要。

## 2. 用示例核实结果

1. 打开分析工作台，查看“分析本季度各区域营收及环比变化”。本季度以数据最大日期定位，为 2026 年第三季度。示例口径按已支付订单的支付金额扣除退款，得到 8,436,758 元。二季度为 6,890,161 元，环比增长 22.45%。
2. 点“明细”回到输入记录，点“SQL”查看查询和参数。点击图中的“华东”可以继续筛选。再输入“改为按渠道分组”，用结果右上方的展开按钮并排查看两次分析。
3. 使用“编辑条件”调整汇总、扣减、筛选或时间口径。确认后保存名称、单位、业务说明和对应的回归用例。在“业务口径”页可以评测、撤销或导出 Skills。
4. 切换到自己的文件。支持 CSV、TSV、扁平 JSON 对象数组、JSONL、单工作表 XLSX 和 SQLite 普通表。多表 SQLite 需要选择一张表。更新文件会创建独立快照，结构相同的旧口径可重新核对，结构变化则隔离。

本地问数支持已有口径、字段、聚合、分组、等值筛选、趋势和比较周期。无法确定字段或计算方式时进入条件编辑器。

### 在设置页配置模型

1. 打开左下角「设置 → 模型 API」。手机从底栏进入。填写兼容 OpenAI Chat Completions 的 API 地址、模型名称和 API Key。免密服务可留空。支持 HTTPS，以及本机 `127.0.0.1`、`localhost` 和 `[::1]` 上的 HTTP。容器内的本机指容器自身。
2. 按服务商给出的路径填写，例如 `https://api.example.com/v1`。粘贴以 `/chat/completions` 结尾的完整地址也可以。使用裸域名时不会自动添加 `/v1`。密钥请填入独立的输入框。
3. 「测试连接」通过 AgentCPM 的 `cpmrt` 发送一条固定消息，不使用当前数据，也不保存更改。测试和模型问数均可能产生费用。点「保存配置」后立即生效。
4. 返回工作台，勾选「使用模型」再发出问题。系统会发送本次问题、字段名、类型和计划格式。原始数据行和分析历史留在本地。核对模型建议的字段、条件与口径后再运行分析。
5. 打开「设置 → 能力与版本」可查看组件和插件。原 `#platform` 链接仍可用。

![模型设置](../docs/dataagent-盘点材料/standard/model-settings.png)

**密钥保存与清除**

- 地址和模型名称保存在工作区。默认只在本次服务运行期间保留密钥，刷新浏览器可继续使用。重启后需补充密钥。勾选「在此工作区记住密钥」会将密钥以明文写入工作区的 `model.json`，文件权限为 `0600`。请保护该目录及备份。
- 已设置的密钥不回传给浏览器。地址不变时，密钥输入框留空可沿用原密钥。更改地址需重新输入密钥。可勾选「不使用密钥」切换为免密，或在「清除配置」中二次确认后移除工作区配置。
- 仍可使用启动环境变量 `DATAAGENT_MODEL_URL`、`DATAAGENT_MODEL` 和可选的 `DATAAGENT_MODEL_KEY`。工作区配置优先，清除后恢复启动配置。沿用环境密钥时只保存引用，地址变更后需要重新配置。

## 3. 在其他应用复用

| 包 | 工具 | 输入和输出 |
| --- | --- | --- |
| [dataagent/profile](plugins/profile) | `data_profile` | 一列标量，返回类型、缺失、基数与常见值 |
| [dataagent/query](plugins/query) | `data_query` | 字段清单和结构化计划，返回 SQLite 分组、合计和明细查询，参数单独绑定 |
| [dataagent/validate](plugins/validate) | `data_validate` | 明细值、汇总方式和实际值，返回复算值、行数和一致性 |
| [dataagent/visualize](plugins/visualize) | `data_visualize` | 标签、数值和图表类型，返回数据点、坐标范围和截取数量 |

四个包都声明 `kind = "plugin"` 和 `subkind = "js"`，不申请文件、凭据或网络权限。数据读取、执行查询和授权由宿主负责。数据表名为 `data`，由宿主提供，日期使用 `YYYY-MM-DD`。标识符只能来自字段清单，筛选值使用参数绑定。调用接口中的 `end` 是开区间，工作台会将界面的截止日加一天。

在已有 Mint 工程中把所需目录放在项目下，按相对路径安装。以下命令只引入探查插件。

```sh
mkdir -p vendor
cp -R "$DATAAGENT_REPO/standard/plugins/profile" vendor/profile
mint --offline add ./vendor/profile
```

使用 Node 22.12+ 也可直接导入 ES 模块的 `run`。可执行 [其他应用示例](examples/other-app.mjs)。真实的 Mint 安装与调用见 [插件隔离测试](tests/test_distribution.py)。

```sh
node examples/other-app.mjs
uv sync --locked --inexact --python 3.12
.venv/bin/python tools/catalog.py
.venv/bin/python tools/build.py plugins
(cd out/plugins && shasum -a 256 -c SHA256SUMS)
```

输出目录 `out/plugins/` 包含四个独立归档、摘要清单和附有归档信息的索引。修改插件后更新版本、执行 `.venv/bin/python tools/catalog.py --write` 并复核索引差异。

## 4. 构建和部署

从 `standard/` 执行。准备好上文的 Studio 访问方式及 FDE wheel。需要 uv、cpmos、mint 和 zstd。Mac 构建使用本机 cpmos。Linux 跨平台构建使用 Studio 同一固定提交中的 [冻结构建入口](https://github.com/Eveosev/agentcpm-studio/blob/0420f468dcbbdde483c0598ef56e493ceecb5970/pipeline/README.md) 与本地已有的 Linux amd64 构建镜像。

```sh
uv sync --locked --inexact --python 3.12
.venv/bin/python tools/components.py --require-fde

# Apple Silicon
.venv/bin/python tools/build.py app --target aarch64-apple-darwin

# Linux x86_64 + musl
.venv/bin/python tools/build.py app --target x86_64-unknown-linux-musl --builder-image cpmos-builder:amd64
```

Linux 原生开发机已安装 cpmos 时可省略 `--builder-image`。Linux 自检需要 Docker。若已有 uv 管理的跨平台 Python，可用 `DATAAGENT_PYTHON_DIR` 指向包含完整版本目录的父目录。

`mint.toml` 是输入配方，使用 `kind = "agent"`。cpmos 产出的 `manifest.json` 中 `manifest.package.kind` 为 `app`。打包脚本在保留内核、依赖与原配方的基础上加入工作台，重算文件清单和目录摘要，执行 `mint release --dry-run` 及离线自检。命令只写本地 `out/`，不会上传 Hub。

### 使用 Docker

从干净的 Linux 解压目录构建。使用有权限的本地终端单独设置随机令牌 `DATAAGENT_ACCESS_TOKEN`，至少 32 个 ASCII 字符。避免把令牌写入镜像、命令历史或仓库。

```sh
docker build --platform linux/amd64 --network none -t dataagent-standard:local .
docker run --rm --platform linux/amd64 --read-only --tmpfs /tmp \
  -e DATAAGENT_ACCESS_TOKEN -v dataagent-private:/data \
  -p 127.0.0.1:8765:8765 dataagent-standard:local
```

浏览器打开 `http://127.0.0.1:8765/` 并输入令牌。镜像使用 UID 10001，挂载目录需允许该用户写入。应用是单用户工作区，应只绑定本机回环地址。关闭服务不会清理已保存的快照。

## 5. 验证与边界

```sh
.venv/bin/python -m pytest
.venv/bin/python -m ruff check dataagent_standard tools distribution tests
DA_BROWSER_CHANNEL=chrome .venv/bin/python -m pytest tests/browser.py tests/browser_model.py
DATAAGENT_TEST_IMAGE=dataagent-standard:local .venv/bin/python -m pytest tests/container.py
```

- 使用 `DATAAGENT_TEST_LAUNCHER` 指向解压后的 `start.sh`，可对成品运行同一组浏览器测试。WebKit 需先执行 `.venv/bin/playwright install webkit`，再设 `DA_BROWSER=webkit` 运行。
- 每次导入最多 8 MiB、10,000 行、64 列和 120,000 个单元格。单次插件请求最多 1 MiB。含公式的工作簿请先转换为值。当前每次分析支持单表、单聚合、单分组和最多八个等值筛选条件。
- 相对时间按数据中的最大日期计算。缺失值不补零。比较期为零或缺失时不显示变化率。浮点复算只验证当前查询结果，正式财务结算需要另行核对原始账目。
- 确认口径仅在本地快照生效。FDE 交接核对字段清单，企业审批、跨租户授权和生产现场验收由部署方另行处理。导出的查询参数、业务说明和聚合结果可能包含敏感信息。
