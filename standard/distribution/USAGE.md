# DataAgent 离线包

macOS 可直接双击 DataAgent.command。应用会先自检，再选择空闲端口打开浏览器。

1. 复核归档旁的 SHA-256，解压到一个空目录。在该目录运行 `./install.sh`，核验清单和离线示例。这个命令仅检查当前目录，不修改系统配置。
2. 运行 `./start.sh --open` 打开本机工作台。若只启动服务，运行 `./start.sh` 并在浏览器打开终端中的完整链接。访问凭据属于本次启动，请勿转发。
3. 示例订单均为合成数据。新建空工作区可用 `./start.sh --home ~/my-data --no-demo --port 0`。默认目录为 `~/.dataagent-standard`，按 Ctrl+C 停止。
4. 模型为可选功能。设置 `DATAAGENT_MODEL_URL`、`DATAAGENT_MODEL` 和可选 `DATAAGENT_MODEL_KEY` 后，在对话框勾选模型。服务仅将当前问题和字段结构发送给指定模型，返回的查询计划经确认后在本地运行。

Linux 成品面向 x86_64 + musl。也可从本目录的 Dockerfile 构建 Alpine 容器。设置不短于 32 字符的随机 `DATAAGENT_ACCESS_TOKEN`，将 `/data` 挂载为可写卷，仅将 8765 端口映射到宿主机的回环地址。用户 UID 为 10001。浏览器打开 http://127.0.0.1:8765/ 后输入令牌。

该应用为单用户使用，工作区保留导入数据、结果与证据。请按组织的数据权限规则保管目录、链接和导出物。请勿将工作区或凭据放到应用目录中。
