# DataAgent 桌面端 · Orca 原生工作区

打开独立的 `DataAgent.app` 即可使用。「项目数据」是 Orca 编辑区内的一种标签。窗口、项目、原生对话、分屏、终端、搜索、编辑器和右侧文件树都由同一个 Orca 进程管理。无需预先安装或启动 Orca。

[工作区集成与验收](<../../docs/dataagent/29 Orca 原生工作区集成与验收.md>) · [飞书产品需求](https://modelbest.feishu.cn/docx/THq6dfEp1oaTvWxK7u1cVWXBnng) · [Figma 组件联动](https://www.figma.com/design/X41Kfjm3yrrOMY65WvXacA/DataAgent?node-id=75-316)

## 使用

1. 默认打开「我的项目」。点左侧「项目数据」旁的加号可创建独立的数据项目。已有本机项目按 Orca 原有方式打开，再点「项目数据」。
2. 拖入文件，或通过「FDE 探查」选择允许读取的资料和字段。点击虚线核对两个字段，确认后才可用于跨表计算。「分析」可查看原始位置和保存成果。
3. 「新对话」沿用 Orca 的原生智能体。输入 `@` 可查项目资料、探查结果、成果以及普通文件。点资产行的 `@` 会在新对话中填好引用，发送仍由用户决定。面板的「记录」可以返回已打开的对话。
4. 「SkyLive」提供文字预览。音视频需要在项目数据的设置中配置实时服务，在会话开始前选定共享范围。切换到其他标签会停止采集。点「采用」后问题与计算依据进入项目分析记录，再点「保存为成果」可供其他原生对话引用。

本地计算和文件探查可离线使用。原生智能体仍需要本机已安装的提供方及相应登录权限。SkyLive 的模型和智能体的模型分开设置。应用首启不会导入旧版资料、复制 Orca 的历史或替用户登录。

## 本机构建

构建机使用 Apple Silicon、macOS、Xcode 命令行工具、Node 24、npm、pnpm、uv。Orca 通过 `packageManager` 固定 pnpm 12.18.0。完整 Swift XCTest 测试需要选中带 XCTest 的 Xcode。首次安装依赖与取得上游源码需要网络。

在 `standard/` 下准备开发环境。

```bash
uv sync --locked --python 3.12
.venv/bin/python -m playwright install chromium
```

- `standard/components.lock.json` 锁定 FDE Harness 的文件名和 SHA-256。私有 wheel 放在 `standard/.local/` 或指定 `DATAAGENT_FDE_WHEEL`。脚本会先校验摘要。
- Mint 运行时沿用 `0.1.84-std`。`DATAAGENT_MINT_HOST` 可以指向已安装的 `mint-host`，同级须有 `cpmrt`。没有设置时沿用标准应用的查找规则。
- 可用 `PLAYWRIGHT_CHROMIUM_EXECUTABLE` 指向已有的 Chromium。`ORCA_SOURCE_URL` 可设为本机 Git 镜像的 `file:///…` 地址。脚本须取到标签 `v1.4.312` 且提交等于 `9e391d93703592dabfb638e4a057bd48c2c52d3e`。
- 使用新的绝对输出目录。构建在临时目录创建源码副本，保留路径供排错。不会修改已装软件、发布安装包、设置系统 CLI 或复用原有 Orca 配置。

```bash
out="$(mktemp -d)/build"
bash orca-desktop/scripts/build_mac.sh "$out"
app="$out/mac-arm64/DataAgent.app"
# 本机接口测试还需把同一份 FDE 组件装入开发环境，并生成测试页面。
.venv/bin/python -c 'import sys; from tools.components import fde_wheel, install_wheel; install_wheel(sys.executable, fde_wheel())'
(cd workbench && ELECTRON_SKIP_BINARY_DOWNLOAD=1 npm ci && npm run build)
bash orca-desktop/scripts/verify_mac.sh "$app" "$out/checks"
```

`build_mac.sh` 先验证两组补丁，再构建每个模块。`package_mac.sh` 只处理已编译的宿主，输出本机临时签名的 Apple Silicon 应用。临时签名没有 Apple 公证。上游自动更新、全局钩子安装与 `orca://` 协议注册已关闭。Orca 的终端守护进程可能经由应用进程启动。恢复检查会验证同一终端的环境变量是否保留。

## 分层维护

| 要改的内容 | 位置 | 约束 |
| --- | --- | --- |
| 升级 Orca | `scripts/build_mac.sh` 和 `orca-1.4.312.patch` | 固定提交、先检查补丁。保留上游许可和全部默认交互路径 |
| 项目与持久化 | `main/project.ts`、`main/service.ts` | 用项目身份识别资料。普通项目文件夹保持原样 |
| 权限 | `main/desktop.ts`、`main/capture.ts`、`service/orca_panel.py` | 主进程确认窗口、来源和目录授权。凭据只在内存中流转 |
| 项目入口、编辑区、对话 | `renderer/ProjectEntry.tsx`、`DataTab.tsx`、`DataEditor.tsx` | 通过原生标签 API 进入或切回。标签间切换不重建导入状态 |
| 引用 | `renderer/references.ts`、`use-project-references.ts`、`service/orca_report.py` | 保留文件搜索，锁定版本，读取时重新校验权限和来源 |
| 资料、关系、实时讨论 | `panel/` 和 `workbench-adapter.patch` | 复用相邻 `workbench` 的组件和服务，只在临时副本上应用补丁 |
| 颜色与图形 | `scripts/panel_theme.py`、`panel/host.css`、`workbench/src/icon.svg` | 由宿主主题映射到项目面板。应用图标按原矢量文件生成 |

## 检查范围

`verify_mac.sh` 可单独对已打包的应用运行。第二个参数是可选的新截图目录。它先校验签名和本机接口，再打开随机的临时主目录，启动自己的 Electron 实例。原生对话测试需要可检测到的 Codex CLI，草稿停留在输入框。测试不会替用户登录或向模型发消息。

- `tests/identity.test.mjs` 核对项目身份、路径、引用排序、可见窗口和共享权限。
- `tests/test_panel.py` 走真实的本地分析服务与授权，部分接口由测试客户端调用。
- `tests/test_live_embed.py` 将打包后的服务加载到独立 Chromium 的子页面。设备与对端均为测试替身。
- `tests/smoke_desktop.py` 从应用首启验证导入、关联、明细、FDE、只读工具、对话、切换、SkyLive 文字预览、终端、文件和重启。
- `tests/smoke_live_desktop.py` 在应用内用生成的音轨和画面验证双向音视频、打断、静音、试算和离开标签后的释放。协议对端只监听本机回环地址。测试不会访问真实设备。

本机数据位于 `~/Library/Application Support/DataAgent Desktop/`。`DataProjects/<项目键>/` 保存已授权快照、版本、只读引用与项目工具。应用创建的项目在 `Workspaces/` 中，用一个「资料」链接提供短引用。外部目录使用绝对引用。项目级工具执行只读权限检查。原生智能体拥有的系统权限另由 Orca 和所选提供方控制，项目的授权规则无法替代操作系统隔离。
