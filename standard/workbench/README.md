# DataAgent 桌面工作区

默认启动独立版。安装包内含工作区、数据服务和运行时，可直接打开，不需要安装或启动 Orca。与外部 Orca 启动器使用不同的项目库，旧启动器的项目与凭据不会自动迁移。[独立应用与后端替换方案](<../../docs/dataagent/28 DataAgent 独立应用与后端替换.md>)

## 开始使用

新建任务就能直接对话，无需先导入文件。在「设置 → 文本模型」测试并保存连接。生成过程中可以停止，未完成的回复可以重试。没有模型也能用本机分析和示例项目。

1. 运行 `./start`，或打开用 `scripts/mac_app.py` 构建的独立应用。首次从源码启动需要 Node、npm、uv、Python 3.12 和仓库使用的本机运行时。命令会按锁文件补齐依赖。独立安装包自带运行时。
2. 用「导入资料」选本地文件，或用「FDE 探查」选择授权来源。也可以点「打开示例项目」，选择城市图书馆、试验台观测或出行体验研究。示例独立存储，使用与普通项目相同的导入和计算路径。
3. 在项目中打开新对话，输入 `@` 选择资料。试用城市图书馆时，可问「@借阅记录 按类别读者编号去重计数」。点任意一组核对原始行，选择「追问这一组」，补上「有多少条记录」。同一个读者可以出现在不同组中，整体人数会独立去重。
4. 点「调整条件」修改计算、分组或筛选。运行之前会看到匹配行数、分组数与空值。点「保存为成果」，其他任务可以用 `@` 引用。资料更新时，旧版本保留，新结果要单独发起重算。
5. 按 `⌘K` 搜索，`⌘N` 新建对话，`⌘O` 导入，`⌘0` 打开关系画布。把标签拖到另一窗格或边缘以移动或拆分。关闭标签保留对话，归档的任务可在左下角恢复。

## 独立工作区的导入与追问

1. 选文件后直接点「加入项目」。要先查内容可勾选「预览后加入」。本机按文件内容识别，文件名没有扩展名也能提交。就绪的资料会出现在画布和 `@` 列表里。同名冲突、加密或读取失败的文件在右栏单独处理。成功项已保存，退出客户端会丢失未完成的导入。
2. 本机按内容识别旧版 Excel 和现代工作簿，支持表头上方的一行标题，会将重名列按顺序区分。读取失败时可点「在对话中处理」，用任务输入框说明分隔方式，按 Esc 返回原草稿。开启预览后，修复的资料仍需确认才加入。本机支持带打开密码的 PDF、现代 Excel 和 Word 文件，密码仅用于当次解锁。加密旧版 `.xls` 请先解锁并另存为 `.xlsx`。解锁成功并授权加入后，项目库会保存可用内容。
3. 若需模型尝试编写读取代码，可在「设置 → 文本模型」里先点「测试连接」。测试仅发一条固定消息，使用当前表单的地址、模型和密钥，保存后才生效。模型请求出错时可从文件旁直接进入设置。每次发送样本都需要单独授权，可查看和编辑样本。默认样本最多取前 10 行、1,200 个字符，二进制数据最多取前 192 字节的十六进制表示。小文件可能包含全文。模型最多尝试两次，解析代码在本机受限环境中运行。加入后可核对提取的表头、行数和样例。
4. 导入时无需说明字段含义。单表分析中，多个日期字段会影响时间分组、或读数含义会改变用量计算时，才在任务里询问。可以选一项、直接回复，或点「先不算」。确认后继续计算，同一项目的其他任务会沿用。点「查看口径」可修改或清除。历史结果保留原口径，更新资料版本后重新判断。

## 独立工作区的源码启动和本地构建

以下命令从 `standard/workbench` 运行。`./start --web` 会输出仅本机可用的临时入口，请妥善保管入口地址。可用 `DATAAGENT_WORKBENCH_HOME` 指定独立数据目录。

```sh
./start
./start --web --home "$HOME/DataAgentLocal"
```

从干净副本打包时，先在上级 `standard` 目录执行 `uv sync --locked --inexact --python 3.12`，确保标准运行时可用。通过 `DATAAGENT_FDE_WHEEL` 指向已锁定的内部 wheel。需要安装 Playwright 的 Chromium，或用 `PLAYWRIGHT_CHROMIUM_EXECUTABLE` 指定现有的 Chromium 可执行文件。打包在 Apple Silicon Mac 上进行，目标必须是新的路径。

```sh
npm ci
../.venv/bin/python -B scripts/mac_app.py "$HOME/Documents/DataAgent.app"
codesign --verify --strict --deep "$HOME/Documents/DataAgent.app"
```

脚本使用本机临时签名。未申请开发者证书、Apple 公证或外部发布。启动后本机服务绑定随机回环端口，桌面退出时先刷新布局，再关闭本机服务。macOS 的项目库默认在 `~/Library/Application Support/DataAgent Workbench/projects.sqlite3`。备份时先退出应用，再复制整个数据目录。数据库未另外加密。

## 计算和权限边界

- 本机分析支持计数、去重、合计、平均、中位数、极值、缺失和重复。按字段或自然日、月、季度、年分组。一次使用一张明细表，或一张主表与一张已确认的补充表。补充键须唯一且非空，主表每行必须匹配。变更来源后需要复核关系。
- 记录数、去重、合计、平均、最小值、最大值会用独立实现复核。中位数、重复和缺失用本机统计。原始行点击可查，导出保留数值。日期按资料记录的日历日期处理。金额等高精度用途需另行验证。
- 单文件上限 16 MB，单表最多 50,000 行、256 列、650,000 个单元格，每次最多 1,000 组。JSON/JSONL 还受标准导入器限制。Excel 只读取可见工作表的缓存值，缺失缓存或存在错误时限制相关字段的计算。文档按关键词定位，SQL 仅读取建表结构。
- 本地 FDE 探查可选择文件或文件夹，再按表和字段授权，文档按整份授权。识别结构时会在本机处理所选的完整文件，项目只保存获准的资料和读取凭据。已绑定的 FDE 目录仍遵循目录本身的授权和读取能力。桌面可绑定已有 `.fde` 的授权目录，网页调试可用 `--fde-root`。撤权、断开或访问范围变化会锁定相应证据。锁定不等于彻底擦除已有副本。
- 自动模式下，普通聊天发送问题和本任务近期已完成的普通对话给已配置的文本模型。`@` 引用和可识别的分析追问优先在本机处理。切换到「仅对话」并引用资料会另发资料名和字段名。历史分析结果和证据行不会自动进入普通聊天。
- 主动选用模型辅助分析时，请求会带问题、字段和上次条件，条件可能包含具体值。返回的条件需要用户确认才执行。不接受模型提供的 SQL。语音模型单独设置，记住密钥会用当前账户可读的明文配置文件。
- SkyLive 通过 MiniCPM 实时协议支持语音、当前结果、指定窗口、摄像头和组合画面。当前结果只按该任务生成摘要，选中分组时只显示该组。窗口模式可能包括该窗口里的其他内容。未连接模型时可用文字预览。音视频采集默认关闭，回听需单独开启，缓存最多 45 秒。通话结束时清空音频缓存，问题及预览仍留在任务中，采用后才写入正式对话。

## P1 更换运行时

1. [运行时接口](server/runtime.py) 由 `server.api.create_app(store, origin, secret, runtime=...)` 注入。默认使用 `LocalRuntime`。`stream` 处理普通聊天，`plan` 提议分析条件，`dispatch` 调用本地受控工具，`realtime` 承接实时连接。P0 只开放已绑定本次分析的调用。项目、任务、资产和实际授权由产品服务管理。
2. [任务请求](server/conversation.py) 通过 `POST /api/{pid}/conversation` 返回逐行 JSON 事件。`requestId` 标识一次请求，`start` 之后用 `sequence` 排序，`delta.from` 按 UTF-16 计数，`done` 或 `error` 结束。停止使用 `POST /api/{pid}/conversation/{request_id}/cancel`。重复请求核对参数并复用回执，重试会产生新编号。重启时标出意外中断，不自动重发。
3. 运行 `../.venv/bin/python -B -m pytest tests/test_conversation.py`，检查测试适配器和本机实现切换时的历史、回执和权限。这些测试不覆盖真实 AgentCPM OS 的跨进程会话归属和播放回执。接入时按方案分能力验收、切换和回退。

## 积木选择

| 组件 | 采用方式 |
| --- | --- |
| 本机 Orca 1.4.312 | 仅用于可选的外部启动器。通过内置 CLI 打开项目、原生会话和对应工具标签。原生模式只依赖已安装的宿主，未修改应用或全局插件。 |
| [Orca 1.4.309](https://github.com/stablyai/orca/tree/6c21a7f1b26fa222553c9dbaffd73342982b6369) | MIT 源码及许可证放在 `vendor/orca`。149 个原始文件由 SHA-256 锁定。用原生输入编辑器、引用胶囊、标签带、拖动与分屏、侧栏、菜单、对话框和回复增量读取逻辑。构建产物 `dist/inputs.json` 的 `orca` 字段记录实际进入脚本的模块。 |
| React 19.2.9、TipTap 3.31.3、Electron 42.11.1 | 由 `package-lock.json` 锁定。`scripts/orca-host.mjs` 适配上游宿主接口，项目数据、资料关系与任务内容由 DataAgent 提供。独立工作区不启动 Git、终端或 Orca 后台。 |
| dataagent/profile、query、validate、visualize 各 0.1.0 | 通过已有标准服务和 0.1.84-std 本机运行时加载，沿用上级目录的组件锁和插件清单。 |
| xlrd 2.0.2 | 本机读取旧版 Excel 工作簿。xlwt 1.3.0 仅用于生成合成工作簿测试。 |
| msoffcrypto-tool 6.1.2、olefile 0.47 | 在本机用用户提供的打开密码处理受支持的 Office 文件。pypdf 7.4.1 只用于生成测试样本。 |
| FDE Harness 0.5.0rc2、Python 3.12.14 | 由上级 `components.lock.json` 和 `uv.lock` 约束，打包时校验 wheel。 |
| DataAgent `9ddb0a739e263ae8c75956fa6f4b975878641ce1` | 复用分析、模型设置、SkyLive 网关、双工客户端、录音和播放。工作区源码为本地新增。未引入 Studio 界面、评审原型运行时、另一个双工协议栈或外部知识库。 |

## 检查

```sh
npm test
npm run check:orca
../.venv/bin/python -B -m ruff check server tests __*.py scripts/mac_app.py
../.venv/bin/python -B -m pytest tests
../.venv/bin/python -B -m pytest tests/browser_workspace.py tests/browser_live.py tests/browser_ingestion.py tests/browser_decisions.py tests/browser_connection.py tests/browser_recovery.py tests/browser_conversation.py
node tests/desktop.cjs "$HOME/Documents/DataAgent.app"
```

- `npm test` 先构建，再检查 Orca 关键组件实际进入脚本、关系图布线、音轨、权限范围和显示精度。如果有上述版本的 Orca checkout，还可执行 `npm run check:orca -- /path/to/orca`，逐一比对源码与上游提交。
- Python 测试包含 20 套随机表结构、120 个问题、480 次分组结果与证据断言。界面测试使用独立目录、虚拟设备和本机模拟的模型接口。可核对样本授权、重试和解析代码执行，不能据此判断真实模型对新格式的识别效果。设置 `DATAAGENT_TEST_BUNDLE` 为应用路径，可重跑同一批界面测试，改用包内 Python、本地引擎、FDE 和静态资源。
- `tests/desktop.cjs` 以独立用户目录实际启动并关闭桌面两次，检查示例、画布、计算、明细和草稿恢复。真实语音模型的理解、时延、实际麦克风与系统窗口授权，以及企业账号撤权和真人可用性仍需单独验收。

## 另选的外部 Orca 启动器

仅在 macOS 显式选择 `./start --orca` 时使用已安装的 Orca。已在 Apple Silicon 和 Orca 1.4.312 上验证后台接入。需要 /Applications/Orca.app 和可用的原生对话提供方。

1. 启动 DataAgent，选择新建的空文件夹或原先由该启动器创建的项目。首次使用时，启动器会把目录作为普通文件夹加入 Orca，在项目内生成 `.dataagent-project`、AGENTS.md、CLAUDE.md 和可执行命令 `./dataagent`。
2. Orca 负责项目、会话、模型选择、历史、快捷键和分屏。首次打开会尝试创建一条空白原生会话。默认提供方未指定时优先用已安装的 Codex。也可随时在 Orca 内新建会话。DataAgent 不替用户发送首条消息。
3. 旁边的 DataAgent 标签提供关系画布、导入、FDE 探查、本地分析和 SkyLive。输入 `@` 可在原生文件搜索中查找「资料」下的版本引用。文件名中有上传资料的名称或 FDE 编号，内容仅指向资产和版本。也可在资料页点「复制引用」，粘贴到原生输入框。旧版本说明会保留，命令会拒绝过期版本和已撤权的资产。
4. 原生对话中的代理可以在项目目录执行 `./dataagent catalog`、`./dataagent schema ID VERSION`、`./dataagent analyze ID VERSION '数量合计'`。双表计算需先在画布确认关联，再加 `--join ID VERSION`。命令提供只读访问，结果会进入所选代理上下文。其他文件和命令的权限由 Orca 及其代理控制。文档和成果目前只提供目录信息。
5. 资料处理模型和 SkyLive 在工具页单独配置。工具页本地计算、模型配置和实时预览保存在 `~/Library/Application Support/DataAgent Orca/` 下的项目库。只复制项目文件夹无法迁移项目。独立工作区的数据和凭据不会自动迁入。关闭工具页后再次用 DataAgent 选择该项目即可恢复。退出启动器会停止本地资料服务。

从本目录运行 `./start --orca` 开发调试。打包需要下文列出的依赖和 Xcode 命令行工具，目标路径需未被占用。

```sh
npm ci
../.venv/bin/python -B scripts/orca_app.py "$HOME/Documents/DataAgent.app"
codesign --verify --strict --deep "$HOME/Documents/DataAgent.app"
```
