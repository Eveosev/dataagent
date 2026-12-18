---
date: 2026-12-18
baseline: DataAgent@9ddb0a739e263ae8c75956fa6f4b975878641ce1 + standard/workbench 本地源码 + standard/orca-desktop 本地集成
upstream: stablyai/orca@9e391d93703592dabfb638e4a057bd48c2c52d3e
---
# 原生工作区桌面集成与修复

[返回记录索引](README.md) · [构建与复测命令](../../../standard/orca-desktop/README.md)

## 验证对象

Apple Silicon 本机应用，标识 `co.modelbest.dataagent.desktop`，临时签名 CDHash 为 `81514672afa7da33dd66603622a33d7900dd068d`。下文集成文件以 `standard/orca-desktop/` 为根。补丁中的路径以文首 Orca 提交为根。`standard/workbench` 与新增集成代码仍在工作区，单独检出 DataAgent 基线提交不包含这些新增文件。

| 构建输入 | SHA-256 |
| --- | --- |
| `orca-1.4.312.patch` | `92463395f420e2526c852fe6dfd0f69ec7fa803c1d42b368f10ec5f70c596784` |
| `workbench-adapter.patch` | `8321b3b44725bebe6afdd62cf17cabb6f61e7d2dc29855f0bb9f7ee6bcb26006` |

## 已修复并复测

| 复现操作 | 改动位置 | 结果 |
| --- | --- | --- |
| 在导入框选中尚未提交的文件，点击一个对话，再切回资料标签 | `renderer/DataTab.tsx:35`、上游补丁中的 `src/renderer/src/components/tab-bar/strip/tab-strip-pointer-gesture.ts:8` | 首次点击即可切换，返回时仍有待导入文件。快捷键和输入法不需要重新实现 |
| 在资料旁点引用，再从「记录」切回 Codex | `renderer/DataEditor.tsx:37`、`renderer/DataEditor.tsx:295` | 新对话保留草稿。返回时仍是一条相同的标签。没有向外发送 |
| 从空项目切回有资料的原项目，退出并重启 | `main/project.ts:28`、`tests/smoke_desktop.py:313` | 空项目不挂载原项目资产。重启后原图 4 个节点、5 条边，两个引用及同一个终端环境变量均保留 |
| 探查维护工单时取消「内部信息」，再访问只读接口 | `tests/smoke_desktop.py:164`、`tests/test_panel.py:136` | 只返回 3 个授权字段。已有 FDE 项目的目录签名与撤权另用接口测试覆盖 |
| 双工讨论时点打断，静音再恢复，切至终端 | `panel/entry.jsx:42`、`tests/smoke_live_desktop.py:71` | 试算仍可查看。合成音轨与视频轨道均已结束，本机对端收到关闭请求 |

## 部分验证

1. 上游 `src/main/window/attach-main-window-services.ts:210` 的许可列表会拒绝窗口采集。用相同 Electron 版本在独立测试窗口复现了拒绝和取消异常。已在 `main/capture.ts:9` 与 `main/desktop.ts:188` 限制发起来源，保留显式选窗，并用空结果处理取消。验证到进入选择流程前的拒绝及取消分支，未获取真实窗口内容。
2. 本机仅有命令行开发工具。`pnpm run verify:computer-native` 运行到 Swift 测试时缺少 `XCTest`。构建验证了原生辅助包签名、打包的终端进程和 PTY，完整 Swift 测试仍需 Xcode。
3. 本机临时签名触发 Orca 内置的终端启动回退。实测重启应用后原 shell 环境仍在。未做多天驻留、系统重启、公证或跨机器分发。
4. 未用真实模型账户发消息。服务端为本机 MiniCPM 协议测试替身。真实模型输出、网络时延、用户授权和实际设备效果留待验收。

## 本机命令结果

- `bash orca-desktop/scripts/build_mac.sh <新输出目录>` 在干净副本构建完成。`tc:node`、`tc:web` 和 16 个测试文件共 48 项上游相关用例通过。
- `bash orca-desktop/scripts/verify_mac.sh <应用路径> <新截图目录>` 在交付位置运行，退出码为 0。7 项 Node 测试、7 项服务接口测试和 2 项浏览器双工测试通过。另有两组实际桌面流程，覆盖重启和两种合成媒体模式。
- 上述命令在 `standard/` 下执行。结果仅对应本机复测，产品验收仍由实际使用人确认。
