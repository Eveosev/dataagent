# DataAgent 离线包

macOS 可直接双击 DataAgent.command。应用会先自检，再选择空闲端口打开浏览器。

1. 复核归档旁的 SHA-256，解压到一个空目录。在该目录运行 `./install.sh`，核验清单和离线示例。这个命令仅检查当前目录，不修改系统配置。
2. 运行 `./start.sh --open` 打开本机工作台。若只启动服务，运行 `./start.sh` 并在浏览器打开终端中的完整链接。访问凭据属于本次启动，请勿转发。
3. 示例订单均为合成数据。新建空工作区可用 `./start.sh --home ~/my-data --no-demo --port 0`。默认目录为 `~/.dataagent-standard`，按 Ctrl+C 停止。
4. 打开左下角「设置 → 模型 API」。点「填入 OpenAI 地址」或填写兼容服务的 Base URL，填入 API Key（无需 `Bearer` 前缀）和 Model。Thinking Effort 先选「模型默认」，服务支持时再指定推理强度。默认走 Chat Completions，使用 Responses 请填以 `/responses` 结尾的完整地址。核对「实际连接」，点「测试连接」或「测试协作」，再点「保存配置」。测试只发送固定消息，可能产生费用。更换地址后需重填密钥。
5. 返回分析工作台，勾选「使用模型」后提问。服务会将当前问题、字段名和类型发给模型，原始数据行留在本机。请先检查问题中有无敏感信息。核对模型建议的计划后点击「运行分析」。
6. 免密服务可留空 API Key。默认只在本次服务运行期间保留密钥。勾选「在此工作区记住密钥」后，密钥会明文写入工作区的 `model.json`，权限为 `0600`。清除配置后恢复使用启动时的 `DATAAGENT_MODEL_URL`、`DATAAGENT_MODEL` 和可选的 `DATAAGENT_MODEL_KEY`、`DATAAGENT_MODEL_REASONING_EFFORT`。

## SkyLive

1. 打开示例分析，点击右上角 SkyLive，点右下方浮标。输入「哪个区域营收最高？」，点「追问华东」，发送「只看这个，按渠道分组」。预览应为 2,310,893 元。继续问「谁贡献了最多增长？」可核对经销占增量的 42.79%。点「回退」撤回预览，点「采用结果」才保存。
2. 文字和点选可离线使用。语音输入需浏览器和麦克风权限，普通听写完成后可修改再发送。浏览器听写和朗读可能使用在线服务。
3. 文字分析可独立使用。全双工在「设置 → 实时语音」单独配置。选择 OpenAI Realtime，填写 Base URL（如 `https://api.openai.com/v1`）、API Key 和实时模型 ID，按模型能力选择 Thinking Effort，测试握手后保存。这一步不会开启麦克风。下次开麦使用新配置。实时语音需要兼容的 WebSocket 服务，单独的文字接口无法接收双工音频。
4. 回到工作台，点 SkyLive → 浮标 → 麦克风 → 开始连续对话。麦克风会持续向所选服务发声音。OpenBMB Realtime、原生 Demo 和 vLLM-Omni 使用约定格式的模型复述来识别问题，也可另选浏览器同步听写。点击输入框左边的波形，可以开启浏览器朗读核验数字。插话会停播，可随时静音或结束。
5. 图表共享限 OpenBMB Realtime 和原生 Demo，默认关闭。回传核验摘要限 OpenAI Realtime，默认关闭。启用后可能向服务商发送分组和金额。实时密钥默认只在进程内保留，勾选记住后会明文保存至 `duplex.json`，权限为 `0600`。服务商可能对测试和使用计费。
6. 点击左侧「追踪记录」检查提问、预览、打断和上下文变化。回放不会重新执行，示例回放不连接外部服务。

其他语音服务可选择 AgentCPM O5 自定义接口（`wss://host/agentcpm`）、MiniCPM-o OpenBMB Realtime（`wss://host/v1/realtime?mode=audio`）、原生 Demo（`wss://host/ws/duplex`）或 vLLM-Omni Duplex（`wss://host/v1/realtime?duplex=1`）。O5 只在网关支持 `checkpoint_profile_id` 时勾选「用模型 ID 选择 O5 网关配置」。DGX Spark 预设仅用于本机 SSH 隧道。

### 自部署 MiniCPM-o 4.5

1. 保持 SSH 隧道连接。检查 `http://127.0.0.1:8045/health`，模型就绪且没有其他通话时再使用。服务仅供一通，最长 10 分钟。
2. 在「设置 → 实时语音」选择「MiniCPM-o 4.5 · DGX Spark」。默认地址为 `ws://127.0.0.1:8045/agentcpm`，模型为 `MiniCPM-o-4_5-Q4_K_M`。无需密钥。测试成功后保存。
3. 开麦后 DGX 收发语音，不接收图表或工具调用。支持的 Mac 默认使用已安装的中文离线听写识别问题。未启用听写时，先核对模型复述，再点「确认试算」或「修改文字」。静音时只发送全零音频，结束后释放连接。

## Linux 容器

Linux 成品面向 x86_64 + musl。也可从本目录的 Dockerfile 构建 Alpine 容器。设置不短于 32 字符的随机 `DATAAGENT_ACCESS_TOKEN`，将 `/data` 挂载为可写卷，仅将 8765 端口映射到宿主机的回环地址。用户 UID 为 10001。浏览器打开 http://127.0.0.1:8765/ 后输入令牌。

该应用为单用户使用，工作区保留导入数据、结果与证据。请按组织的数据权限规则保管目录、链接和导出物。请勿将工作区或凭据放到应用目录中。
