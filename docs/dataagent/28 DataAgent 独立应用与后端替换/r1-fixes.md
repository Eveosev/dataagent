---
date: 2026-12-18
baseline: DataAgent@9ddb0a739e263ae8c75956fa6f4b975878641ce1 + standard 工作区本地改动
target: Apple Silicon macOS
---

# 独立应用首轮实施与验证

路径以 standard/workbench 为起点。行号对应上述基线加本轮本地代码。自动化结果供试用评审，不代替人工验收。

## 交付与复现

| 关注点 | 输入及可观察结果 | 位置 |
| --- | --- | --- |
| 独立启动，已修复 | 直接启动 DataAgent.app，创建项目。进程使用包内服务，无需外部 Orca。用隔离主目录和系统最小 PATH 连续启动两次，通过。另需在未安装过 Orca 的机器验证。 | desktop/main.cjs:55，scripts/mac_app.py:66，tests/desktop.cjs:47 |
| 空项目对话，已修复 | 空项目直接提问，收到增量后停止、重试，再重启。未配置文本模型时可以进入设置后重试。已配置的 deepseek-v4.1-flash-mb 在隔离任务完成两轮上下文测试，包内服务另完成一次真实问答。使用合成问题，未附项目文件。 | server/conversation.py:67，tests/browser_conversation.py:69、159 |
| 资料与证据，已验证 | 上传与授权来源同图显示。示例中对借阅记录按类别统计读者编号，整体去重 119 人。能打开分组原始行，重启保留未发草稿。 | tests/desktop.cjs:70、84，tests/browser_workspace.py:50、120 |
| 后端切换，部分验证 | 用测试适配器、本机实现、测试适配器先后打开同一项目，温度 21、25 的均值均为 23。重复请求只调一次工具，历史任务编号不变。真实 AgentCPM OS 跨进程会话仍待对拍。 | server/runtime.py:32，server/api.py:205，tests/test_conversation.py:58 |
| SkyLive，部分验证 | 在模拟设备和本机测试服务上检查展示范围、拒绝共享、结束和采用。待测真实设备、模型时延和播放回执。 | tests/browser_live.py:115、135、210、254 |

## 复核命令

在 standard/workbench 运行。APP 指向要验收的 DataAgent.app。命令成功时退出码均为 0。

```sh
APP="$HOME/Documents/DataAgent-Orca/P0 独立版/DataAgent.app"
npm test
npm run check:orca
(cd .. && .venv/bin/python -B -m pytest -q tests)
../.venv/bin/python -B -m pytest -q tests
DATAAGENT_TEST_BUNDLE="$APP" ../.venv/bin/python -B -m pytest -q tests/browser_*.py tests/test_mac_app.py
codesign --verify --strict --deep "$APP"
node tests/desktop.cjs "$APP"
du -sk "$APP"
```

1. 上游 Orca 6c21a7f1b26fa222553c9dbaffd73342982b6369 的 149 个文件校验一致，134 个模块进入前端产物。前端 9 项、标准服务 284 项、工作区 243 项、包内回归 45 项通过。包内回归含复跑的打包检查，各组不可直接相加。
2. 实测安装目录占用 427,204 KiB，约 417.2 MiB。完整集成样包约 727.1 MiB。框架约 228.5 MiB，服务约 185.6 MiB。测量口径见[独立应用模块盘点](<../../dataagent-盘点材料/独立应用模块盘点/README.md>)。
3. 本机临时签名验证通过。没有 Apple 公证、外部分发或线上切换。现有独立工作区沿用原目录，外部 Orca 启动器的项目库不自动迁移。
