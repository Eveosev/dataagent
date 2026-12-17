# DataAgent Standard

DataAgent 是一个可单独运行的数据分析工作台，使用 Studio 的导航、搜索、抽屉和移动布局。应用把字段探查、只读查询、结果复核和图表生成拆成了四个 Mint 插件。其他应用可以只装其中一个。

[应用与插件索引](index.json) · [架构与分工](../docs/dataagent/22%20DataAgent%20标准应用与插件复用.md) · [图表抽屉](../docs/dataagent-盘点材料/standard/studio-drawer.png) · [双结果画布](../docs/dataagent-盘点材料/standard/studio-map.png) · [手机界面](../docs/dataagent-盘点材料/standard/phone.png)

![合成订单的季度营收分析](../docs/dataagent-盘点材料/standard/studio-workbench.png)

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
2. 点对话中的结果卡或「展开图表」，在 Studio 抽屉里选择华东。点「来源明细」回查订单，点「SQL」核对查询与参数。关闭抽屉后输入「改为按渠道分组」，点「采用结果」后可用「打开结果画布」并排查看两次分析。
3. 关闭“实时预览”，使用“编辑条件”调整汇总、扣减、筛选或时间口径。确认后保存名称、单位、业务说明和对应的回归用例。在“业务口径”页可以评测、撤销或导出 Skills。
4. 点击「导入数据」或拖入文件。支持 CSV、TSV、扁平 JSON 对象数组、JSONL、整本 XLSX 和 SQLite 普通表。SQLite 可选择业务表。更新文件会创建新快照，上一版仍可查询。

本地问数支持已有口径、字段、聚合、分组、等值筛选、趋势和比较周期。无法确定字段或计算方式时进入条件编辑器。

### 从结果卡查看详情

- 对话卡片、图表和收藏看板使用同一个 Studio 抽屉。点其中的分组只查看该组的数值和复核结果，点「选中并追问」才将选区带回工作台。按 Esc 关闭抽屉，输入框中的草稿保留。
- 当前已保存的分析可以看图表、分析依据、来源明细和 SQL。预览、原分析、上次分析和看板卡只展示各自的图表与依据。需要追查收藏结果的明细时，先点「打开分析」。
- SkyLive 的文字讲解卡可以打开对应分组。预览中的「查看追踪」和菜单中的「协作追踪」在抽屉里显示事件和上下文，左侧「追踪记录」仍能打开完整页面。打开抽屉会停止采音，关闭后需要重新开麦。

### 探索 Excel 工作簿

1. 上传原始 `.xlsx`。DataAgent 先在本机读取可见工作表，保留原始行号。多表或复杂布局会打开「探索工作簿」。未配置模型时，普通单表可直接导入，勾选「导入单张 Excel 时也先看预览」可先核对范围。
2. 在[设置 → 模型 API](#在设置页配置模型)保存文字模型。勾选「上传时用 AI 探索 Excel」，或在预览中输入分析目标再点「AI 探索」。上传后也可以打开「配置模型 API」，保存后回到预览点「刷新配置」。可随时停止探索，继续使用当前预览。
3. 例如输入「按客户看实际销售额，检查总览和明细是否重复」。模型可以请求本机检查指定区域、验证末行是否等于前面各行之和、比较两列键的重合度和唯一性。模型提出数据区域、表头行数、优先分析的表和建议问题。工作台验证实际坐标、区域重叠和可用记录，在本机展示样本与检查结果。模型没有文件、网络或 SQL 执行工具。
4. 核对勾选的区域，必要时修改 Excel 地址和表头行数，点「更新预览」。地址包括表头，无表头填 `0`。例如表头在第 5 行，明细截至第 8 行，第 9 行是合计，可取 `B5:D8`。发现末行与前面金额相等时，按实际业务判断是否点「排除末行」。
5. 点「导入」。一张表可有多个互不重叠的选区。每个选区独立保存，汇总表与明细表不会自动合并。数据来源页能切换快照、查看分析范围与模型建议。点击建议问题会填入输入框，由你确认发送。分析后点「明细」回查原工作表和单元格。

**数据发送范围**　默认只在本机探查。使用 AI 时向已配置的文字模型发送分析目标、可见表名、推测的表头、布局和统计信息。推测出的表头可能包含业务内容。勾选「允许发送少量样本值」后，才会额外发送所探查区域的截断样本，每次每个区域最多 8 行、8 列，每个值最多 64 个字符。原文件、隐藏页内容和公式表达式不随请求发送。一次探索可能调用模型多次，服务商可能计费。

**接入本地 API**　沿用当前登录会话。用 `POST /api/sources?name=报表.xlsx&explore=true` 发送文件字节，返回工作簿 `key` 和预览 `version`。后续路径相对 `/api/workbooks/{key}`，请求体为 JSON。

| 操作 | 输入与效果 |
| --- | --- |
| `POST /explore` | `model_revision` 来自 `GET /api/settings/model` 的 `revision`。可传 `goal` 和 `include_samples`（默认关闭）。只更新建议，未写入数据来源。 |
| `POST /adjust` | 传当前 `version`、从 0 开始的区域 `index`、`range` 和 `header_rows`，返回新预览。 |
| `POST /local`、`POST /stop` | 传 `{}`，分别恢复本地识别、停止当次模型请求。 |
| `POST /import` | 传当前 `version`，可用 `selected` 指定区域下标、`primary` 指定优先项。一次事务保存所选区域，返回优先项与 `workbook.sources`。 |
| `DELETE /api/workbooks/{key}` | 放弃临时预览，无请求体。导入完成、关闭、闲置 30 分钟或退出服务后释放临时数据。 |

直接使用 `POST /api/sources?name=报表.xlsx` 时不请求模型，按本地建议分别导入。可用 `table` 指定工作表名。大文件的临时读取和保存均需占用本机磁盘。

### 启动 SkyLive 实时协作

在分析工作台打开结果，点右上角 **SkyLive**。图表右下角会出现浮标。点浮标输入问题，或直接选中图上的分组。拖动浮标可移动，双击复位。应用内快捷键为 `Ctrl + Shift + Space`，直达路径为 `#collaborate`。[交互原型和设计文件](../README.md#readme)

| 在示例订单里依次尝试 | 可核对的结果 |
| --- | --- |
| 输入「哪个区域营收最高？」 | 华东高亮，本期 2,310,893 元，占总营收的 27.4% |
| 点「追问华东」，发送「只看这个，按渠道分组」 | 预览华东各渠道营收，顶部提示「未保存」 |
| 点「谁贡献了最多增长？」或直接点经销 | 经销净增 260,242 元，占华东净增额 608,145 元的 42.79% |
| 点「回退」，或先「结束协作」再「采用结果」 | 回退恢复原图和选区。结束协作保留预览，采用才写入分析历史 |

点输入框左边的波形打开协作选项。默认在本地计算。点击空白可收起输入框，保留草稿。长问题收起后，可在选项里恢复。按 `Esc` 可逐步停止、收起和退出。工作台左侧的普通输入框仍可使用。

**模型辅助分析**

1. 在「设置 → 模型 API」[配置文字模型](#在设置页配置模型)。点「测试协作」发送一条固定消息，可能产生费用。保存后，在协作选项中勾选模型。文字分析不依赖 DGX 或实时语音服务。
2. 开启后会发送本次问题、可用维度名、视图结构和选区引用。服务端通过 `/chat/completions` 接收 SSE 或普通 JSON，校验动作并在本地计算。此接口不附带原始记录、截图、历史消息、SQL 和计算结果。请先检查问题中的敏感信息。
3. 模型提出的筛选、分组和图形调整默认需要核对，勾选「直接试算」可跳过建议核对。预览仍需手动采用。点「停止」或直接改口可以丢弃旧响应。服务端是否终止推理以服务商回执为准。

### 接入全双工模型

1. 打开左下角 **设置 → 实时语音**（`#settings/duplex`），选择协议，填写 Base URL、API Key 和实时模型 ID。选 **OpenAI Realtime** 可点「填入 OpenAI 地址」，支持推理的语音模型可另选 Thinking Effort。文字和语音配置分别保存，更换服务后需重填密钥。支持 WSS / HTTPS，本机回环地址也可用 WS / HTTP。地址中不要放凭据。
2. 点 **测试连接**。测试只握手和交换会话参数，可能产生费用，不请求麦克风权限，不发送音频、图表或订单。核对返回的采样率和输入方式，再点 **保存配置**。握手成功后，还需在真实设备上验证语音和打断。
3. 返回工作台，点 **SkyLive → 浮标 → 麦克风 → 开始连续对话**，允许麦克风。使用本机地址或 HTTPS。可用上面的三句示例验证指代、金额和贡献率，再尝试「等等，换华南」，核对 1,877,020 元。说话时可以插话，也可以点停止、静音或结束连续对话。切到后台、打开弹窗、离开协作会关闭采音。
4. 进入「追踪记录」，按「回答编号」筛选。每次连接在当前分析内获得一个编号，例如 `M1`。断开后重连会产生 `M2`。两次连接各自的 `V1` 可分开查看。老记录缺少连接编号时仍按原回答显示。
5. 「收到音频」表示本机服务收到第一段数据。「开始播放」「播放完成」「停止播放」依据浏览器回执。打断后在「执行详情」分别查看停止下发和模型服务的取消确认。没收到确认时保留未知状态。追踪库不保存音频、图像、原始转写或密钥。采用后分析历史会保留已提交的问题。
6. 意外断线后点「重新连接语音」，核对服务和授权后开始。工作台保留当前分析和预览，旧语音和工具请求不会重发。重启应用后可回看追踪记录，从已保存的分析继续。参见[双工回归场景和 Session 配套升级记录](../docs/dataagent/24%20DataAgent%20实时交互分析技术方案/r1-fixes.md)。

| 服务协议 | 地址示例 | 输入和反馈 |
| --- | --- | --- |
| [OpenAI Realtime](https://developers.openai.com/api/docs/guides/realtime-websocket/) | `https://api.openai.com/v1` 或 `wss://host/v1/realtime` | 连接时带上所选模型 ID，推理档位可选。24 kHz PCM16。默认使用 `analyze_view` 工具，按原调用 ID 回填处理状态。填入转写模型后改用最终转写。可选授权回传已核验的结果摘要，可能包含分组和金额。 |
| AgentCPM O5 · 自定义接口 | `wss://host/agentcpm` | 适用于 O5 v4 语音服务，自动附加 `mode=audio`。默认由服务端选择模型，名称用于显示。只有网关支持 `checkpoint_profile_id` 时才勾选「用模型 ID 选择 O5 网关配置」。 |
| MiniCPM-o 4.5 · DGX Spark（AgentCPM O5） | `ws://127.0.0.1:8045/agentcpm` | O5 v4 语音入口。每秒一帧 16 kHz 单声道 Float32，返回 24 kHz 语音和模型字幕。仅连接本机隧道。 |
| [MiniCPM-o · OpenBMB Realtime](https://github.com/OpenBMB/MiniCPM-o-Demo/blob/main/docs-app/content/docs/en/realtime-api/overview.md) | `wss://host/v1/realtime?mode=audio` | `session.init` / `input.append`。16 kHz 浮点音频输入，24 kHz 输出。仅勾选共享图表才会切到 `mode=video`。 |
| [MiniCPM-o · 原生 Demo](https://github.com/OpenBMB/MiniCPM-o-Demo/blob/main/docs/en/api/duplex.md) | `wss://host/ws/duplex` | `prepare` / `audio_chunk`。每次自动生成会话 ID。原生 Demo 和 OpenBMB Realtime 由服务端决定实际模型，设置中的名称用于本地识别。 |
| [vLLM-Omni · Duplex](https://github.com/vllm-project/vllm-omni/blob/main/docs/serving/realtime_duplex_api.md) | `wss://host/v1/realtime?duplex=1` | 按模型名建立会话，要求服务声明连续输入与打断能力，支持 16 kHz 输入、24 kHz 输出的 PCM16 配置。 |

#### 使用自部署的 MiniCPM-o 4.5

1. 在运行 DataAgent 服务的机器上按部署说明打开 SSH 隧道。`curl --noproxy '*' http://127.0.0.1:8045/health` 应返回 `ready=true`、`busy=false`、`mode=full_duplex`。网页试讲、原生 WebSocket 和 O5 共用一个会话名额，单次最长 10 分钟。
2. 在 **设置 → 实时语音** 选 **MiniCPM-o 4.5 · DGX Spark**。地址和 `MiniCPM-o-4_5-Q4_K_M` 自动填入。测试会校验模型名称、音频格式和会话握手。无需 API Key。使用非默认端口时改成本机映射端口。这里不接收图表、工具调用或自选音色。
3. 在 **SkyLive → 浮标 → 麦克风** 检查识别方式。安装了中文听写资源的 macOS 26 及以上版本可使用[系统离线听写](https://developer.apple.com/videos/play/wwdc2025/277/)。可用时默认勾选，确认开麦后才处理声音。DGX 继续接收声音并返回语音。DataAgent 根据本机听写的最终文字试算，结果由工作台核验。
4. 未开启听写时，DGX 返回的是模型自己说的话。复述可能遗漏「只看这个」等限定词。浮标会展示复述，核对后点 **确认试算** 或 **修改文字**。本机听写不可用时，可另选浏览器同步听写。静音会丢弃未完成的输入，并以全零音频维持连接。结束通话后释放会话。
5. 从源码运行时，可在装有 macOS 26 或以上 SDK 的 Apple Silicon Mac 执行 `.venv/bin/python tools/build.py dictation`，再启动应用。macOS 成品构建时自动检测 SDK。未编入听写组件、系统不支持或缺少中文资源时，应用不会自行下载资源。

**语音与数据范围**

- 全双工需要提供相应 WebSocket 接口。只提供 `/chat/completions` 时仍可文字提问和使用浏览器听写。未配实时服务时点麦克风，确认「开始听写」，可先修改最终文字再发送。中间字幕不会执行。
- OpenBMB Realtime、原生 Demo 和 vLLM-Omni 按受限复述模式工作。工作台仅提取模型以「你问的是，…」完整复述的问题。模型未按约定复述时请改用文字，或在浏览器支持时单独勾选「浏览器同步听写」。语音识别和模型复述都可能出错，请核对预览。
- 如需听到核验后的数字，可在原生双工会话开始前勾选「通过浏览器朗读讲解」，此时浏览器朗读本地结果，替代模型复述的声音。浏览器听写和朗读可能使用在线服务。开启协作分析模型时，识别的问题也会走上面的分析模型接口。
- 连续对话会持续向所选语音服务发送声音。可在 OpenBMB Realtime 和原生 Demo 会话开始前选择共享当前图表。只发当前应用中可见的柱状图或折线图及标题，可能包含数值、分组和选区。无摄像头、桌面或其他应用采集。图表共享、同步听写均需逐次勾选。
- 密钥默认仅留在进程内，服务重启后需要重填。主动勾选记住密钥时会明文保存到工作区 `duplex.json`（权限 `0600`）。
- 也可在启动前设置 `DATAAGENT_DUPLEX_URL`、`DATAAGENT_DUPLEX_MODEL`、`DATAAGENT_DUPLEX_PROTOCOL`（`openai`、`agentcpm-o5`、`o5-realtime`、`minicpm`、`minicpm-legacy` 或 `vllm`）和可选的 `DATAAGENT_DUPLEX_KEY`。OpenAI 可额外设置 `DATAAGENT_DUPLEX_VOICE`、`DATAAGENT_DUPLEX_TRANSCRIPTION`、`DATAAGENT_DUPLEX_REASONING_EFFORT`。自定义 O5 可设置 `DATAAGENT_DUPLEX_USE_MODEL_PROFILE=1`。

### 实时预览与追踪记录

示例订单默认开启实时预览。导入自己的文件后，先完成一次普通分析，再勾选输入框上方的“实时预览”。预览使用本地规则、只读查询和明细复算，沿用当前指标及其固定筛选。需要更换指标时，回退到已保存的分析并关闭实时预览。勾选“使用模型”会切换到普通模型问数。

1. 点图表或表格里的“华东”，选择“选中并追问”。输入“只看这个，换成按渠道”，本期应为 2,310,893 元。
2. 输入“等等，换华南”，本期应为 1,877,020 元。再输入“只看华东直营”，应为 936,574 元。计算中可以直接发送新问题，或点“停止”。晚到的旧回答不能覆盖新图。
3. 点“回退”可逐步撤回最近的预览。点“采用结果”才写入分析历史并按工作区配置关联 FDE 证据，随后可导出、收藏或查明细。临时会话最多保留五张预览，刷新页面或切换数据源后从已保存的分析重新开始。
4. 打开“追踪记录”，按会话、轮次、回答或事件类型筛选。拖动时间轴比较相邻事件的上下文，点“来源”回到触发事件。回放只读取本机追踪库，不重新执行查询、播放或采用。导入数据的字段、选区值、金额与问题原文不写入追踪库。

“全双工改口示例（模拟）”包含 27 条离线事件。第 12 条切换到华南，第 13、14 条丢弃旧字幕与音频，第 27 条生成预览。示例不采集麦克风或屏幕，也不连接真实 Duplex Omni 服务。

### 在设置页配置模型

打开左下角「设置 → 模型 API」（`#settings`）。手机从底栏进入。文字问数和 SkyLive 文字协作共用以下配置。

| 字段 | 填法 |
| --- | --- |
| Base URL | OpenAI 可点「填入 OpenAI 地址」使用 `https://api.openai.com/v1`。兼容服务按供应商给出的路径填写，核对下方「实际连接」。 |
| API Key | 只填密钥，无需 `Bearer` 前缀。免密网关可留空。 |
| Model | 填写此密钥可访问的模型 ID。 |
| Thinking Effort | 建议先选「模型默认」，请求省略推理参数。明确选择 `none` 会发送该值。支持的档位取决于模型，若服务拒绝该参数，请切回默认。 |

1. 默认使用 [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)，也能粘贴以 `/chat/completions` 结尾的完整地址。使用 [Responses](https://developers.openai.com/api/reference/resources/responses/methods/create) 时填写完整地址，如 `https://api.openai.com/v1/responses`。两种接口分别使用 `reasoning_effort` 和 `reasoning.effort`。仅 OpenAI 官方裸域名自动补 `/v1`。支持 HTTPS，以及本机 `127.0.0.1`、`localhost` 和 `[::1]` 上的 HTTP。容器内的本机指容器自身。
2. 点「测试连接」验证问数通道，点「测试协作」验证 SkyLive 文字通道。测试只发送固定消息，不发送当前数据，也不保存更改。测试和模型问数均可能产生费用。点「保存配置」后新请求立即使用该配置。
3. 返回工作台，勾选「使用模型」再发出问题。系统会发送本次问题、字段名、类型和计划格式。原始数据行和分析历史留在本地。核对模型建议的字段、条件与口径后再运行分析。
4. 打开「设置 → 能力与版本」可查看组件和插件。原 `#platform` 链接仍可用。

![OpenAI 兼容接口与推理强度设置](../docs/dataagent-盘点材料/standard/openai-settings.png)

**密钥保存与清除**

- 地址和模型名称保存在工作区。默认只在本次服务运行期间保留密钥，刷新浏览器可继续使用。重启后需补充密钥。勾选「在此工作区记住密钥」会将密钥以明文写入工作区的 `model.json`，文件权限为 `0600`。请保护该目录及备份。
- 已设置的密钥不回传给浏览器。地址不变时，密钥输入框留空可沿用原密钥。更改地址需重新输入密钥。可勾选「不使用密钥」切换为免密，或在「清除配置」中二次确认后移除工作区配置。
- 仍可使用启动环境变量 `DATAAGENT_MODEL_URL`、`DATAAGENT_MODEL` 和可选的 `DATAAGENT_MODEL_KEY`、`DATAAGENT_MODEL_REASONING_EFFORT`。工作区配置优先，清除后恢复启动配置。沿用环境密钥时只保存引用，地址变更后需要重新配置。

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

若重复构建时 `COPY` 后的文件未通过清单校验，先确认 Linux 归档的 SHA-256，再从该归档直接构建，保留镜像内的完整性检查。

```sh
shasum -a 256 -c dataagent-standard-0.1.0-x86_64-unknown-linux-musl.mint.tar.zst.sha256
zstd -dc dataagent-standard-0.1.0-x86_64-unknown-linux-musl.mint.tar.zst |
  docker build --no-cache --platform linux/amd64 --network none -t dataagent-standard:local -
```

## 5. 验证与边界

```sh
.venv/bin/python -m pytest
.venv/bin/python -m ruff check dataagent_standard tools distribution tests
DA_BROWSER_CHANNEL=chrome .venv/bin/python -m pytest tests/browser*.py
# 可选，需本机中文听写和空闲的真实 DGX 隧道。新建临时工作区，使用系统合成的四句中文，不打开设备麦克风。
DATAAGENT_DGX_LIVE=1 DA_BROWSER_CHANNEL=chrome .venv/bin/python -m pytest -s tests/dgx_live.py
# 可选，100 轮本机交互和 100 轮乱序改口。使用模拟回调和静音音频，不含模型推理及物理设备耗时。
DA_BROWSER_CHANNEL=chrome .venv/bin/python -m pytest -s tests/benchmark_skylive.py
DATAAGENT_TEST_IMAGE=dataagent-standard:local .venv/bin/python -m pytest tests/container.py
```

- 使用 `DATAAGENT_TEST_LAUNCHER` 指向解压后的 `start.sh`，可对成品运行同一组浏览器测试。WebKit 需先执行 `.venv/bin/playwright install webkit`，再设 `DA_BROWSER=webkit` 运行。
- Excel（`.xlsx`）按行读取，DataAgent 不设固定文件大小、工作表数、行数、列数或单元格总数上限。实际容量取决于本机资源。空白页和隐藏页跳过。公式只读取文件保存的结果，可能过期。缺少有效缓存或报错的单元格显示为空，涉及这些列的计算会暂停。可在 Excel 重算并保存后更新文件。数据来源页预览前 10 行，分析和复算覆盖选区内所有匹配记录。
- CSV、TSV、JSON、JSONL 和 SQLite 每次导入最多 8 MiB、10,000 行、64 列和 120,000 个单元格。单次插件请求最多 1 MiB。Excel 会自动分批调用插件。当前每次分析支持单表、单聚合、单分组和最多八个等值筛选条件。
- 相对时间按数据中的最大日期计算。缺失值不补零。比较期为零或缺失时不显示变化率。浮点复算只验证当前查询结果，正式财务结算需要另行核对原始账目。
- 确认口径仅在本地快照生效。FDE 交接核对字段清单，企业审批、跨租户授权和生产现场验收由部署方另行处理。导出的查询参数、业务说明和聚合结果可能包含敏感信息。
