---
date: 2026-12-17
branch: standard
baseline: Eveosev/dataagent@80e960b11b6125e226cdbef06c3fe9abd132f3ee
implementation: Eveosev/dataagent@5f10bb6c59c8fa022e5892e96ad1f14b33d1fb61
studio_pin: Eveosev/agentcpm-studio@0420f468dcbbdde483c0598ef56e493ceecb5970
studio_checked: Eveosev/agentcpm-studio@835624e32041a7dbf011b1ff2f4db576d8611f1d
macos_arm64_sha256: 23ad11c3604251d538c47251dd2ca29fe9590d6a7212de793d178805be854aee
---
# Studio 结果卡和抽屉

[工作台入口](../../dataagent-盘点材料/standard/studio-workbench.png) · [华东分组详情](../../dataagent-盘点材料/standard/studio-drawer.png) · [两次分析并排查看](../../dataagent-盘点材料/standard/studio-map.png)

## 1. 积木选择

1. 复用 [组件锁](../../../standard/components.lock.json) 中的 `local/studio-ui@0.1.0`。核对 Studio 主分支后，`packages/studio-ui` 与锁定提交内容一致。沿用 Studio 的结果卡、抽屉和页签选中效果，入口为 `packages/studio-ui/web/studio.js:142–146,202–205` 和 `packages/studio-ui/web/studio-motion.js:1–16`。
2. DataAgent 负责关联分析结果、加载来源明细和管理选区。所有入口共用一个抽屉，关闭时终止未完成的请求并释放图表监听。模型配置、语音协议和数据快照保持原样。

## 2. 交互与复现

以下路径相对 [standard](../../../standard/)，行号以文首的实现提交为准。

| 操作 | 核对结果 | 位置 |
|---|---|---|
| 从对话卡或「展开图表」打开各区域营收，点华东 | 显示 2,310,893 元，占 27.4%。切换页签保留选中项。点「选中并追问」才把分组带回输入框 | `web/desk.js:135–179`、`web/result-drawer.js:7–78` |
| 先看明细，再快速切到 SQL 或关闭抽屉 | 当前已保存的分析提供四个页签。迟到的明细不能覆盖新页签和后开的编辑器。按 Esc 返回原入口并保留草稿 | `web/app.js:38–45,78–100`、`web/result-drawer.js:64–111` |
| 预览华东各渠道，回看原分析或其他数据源的收藏 | 预览、原分析、上次分析与收藏只展示各自的图表和依据。表格缩略图保留表格形态。点「打开分析」或画布里的图表才切换工作台 | `web/app.js:688–713`、`web/pages.js:171–174`、`web/charts.js:135–146`、`web/map.js:6–65` |
| 从 SkyLive 讲解卡点箭头，或在预览中点「查看追踪」 | 查看分组不会发送问题。追踪抽屉保留当前分析，展示时间轴和上下文变化。侧栏仍能访问完整追踪页 | `web/collaborate.js:355–373,442–446`、`web/traces.js:190–223,414–421` |
| 开麦时手动打开抽屉 | 沿用已有隐私行为，停止采音。关闭后需要手动重新开麦。直接点 SkyLive 主图仍可选中分组 | `web/collaborate.js:172–175`、`web/app.js:391–395`、`tests/browser_drawers.py:211–225` |

## 3. 验证范围

在 `standard/` 中执行以下命令。验证离线包时，将 `DATAAGENT_TEST_LAUNCHER` 设为解压目录下 `start.sh` 的绝对路径。WebKit 使用 Playwright 安装的浏览器。

```bash
DA_BROWSER_CHANNEL=chrome .venv/bin/python -m pytest tests/browser_drawers.py
DA_BROWSER=webkit .venv/bin/python -m pytest tests/browser_drawers.py
```

1. Python 常规回归 275 项通过。Chrome 和 WebKit 分批回归，按用例去重后各 61 项通过，其中抽屉专项各 9 项，见 `tests/browser_drawers.py:10–287`。覆盖 320、390、768 像素宽度、表格回查、键盘返回、预览隔离、画布切换、明细延迟和模拟麦克风释放。
2. 本机 Apple Silicon 包自检通过。8768 端口返回的 46 份前端文件与归档摘要逐一相符。使用示例订单回读了工作台入口、分组、依据、SQL 和关闭后的键盘焦点。
3. 语音使用模拟采集和本地协议服务。上轮 DGX 的[实机记录](r1-fixes.md)单独保留。本轮没有新增 DGX 或 OpenAI 真实通话，实机回声和手动验收仍需现场验证。
