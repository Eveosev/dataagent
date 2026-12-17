---
date: 2026-12-17
branch: standard
baseline: Eveosev/dataagent@89b0eb066b25ee8502f7010dfe61c53153628467
implementation: Eveosev/dataagent@e66e26fcb6e73f39cfdd2fba25368cd7626ace7d
kernel_master: agent-kernel@f41fbee0f6ab47bada66b164f630365b02d4e349
kernel_candidate: agent-kernel@208231a152d7ec5abffb0932c1221060ea51be8d
status: 直连路径已修复，DGX 合成语音实测通过，OpenAI 真实端点与配套 Host 迁移待验
---
# SkyLive 双工回执和 Session 配套升级

## 1. 本次交付

**已修复**　同一次分析可以多次开启语音。每个连接都有本地编号，如 `M1`、`M2`。在「追踪记录 → 回答编号」选 `M2 · V1`，只看第二次连接的第一条回答。点击「来源」可回溯所对应的音频或操作。历史记录缺少连接身份时保留原编号，无法可靠拆分的旧事件不回填。

**待升级**　当前链路为浏览器 → DataAgent FastAPI → 模型 WebSocket。连接编号是当前分析内的本地代号。尚未启用 AgentCPM Host 的模型会话控制协议。下表路径相对 [standard](../../../standard/)，行号基于 `e66e26fc`。

| 复现输入 | 修复和核验结果 | 位置 |
|---|---|---|
| 同一分析断开再开，两端的第一条回答同名 | Trace 按分析、连接和回答定位。连接关闭、静音等事件独立记录。旧连接退出不能清除新连接的输入许可 | `dataagent_standard/voice_api.py:137–227`、`web/traces.js:35–49,104–121` |
| V2 已经到达，V1 的 40 毫秒停播回执才到 | 只截断 V1 对应的媒体项，迟到和重复回执不会取消 V2。客户端先检测、服务端先检测和手动停止均已覆盖 | `dataagent_standard/voice_stream.py:103–126,191–259`、`tests/test_voice_trace.py:63–103` |
| 模型先结束或已回到监听，播放器稍后才完成 | 保留最近 64 个有音频的回答作为回执目标。以已播放采样点计算时长。收到模型结束事件且播放进度到达末尾才记完成。10 段各 10 毫秒合计 100 毫秒。播完再静音没有额外打断 | `web/voice-playback.js:14–91`、`dataagent_standard/voice_stream.py:141–184,397–407` |
| 模型撤销确认晚到或重复到达 | 停止向浏览器交付、播放器停播、服务端报告取消分别记录。缺确认时后端状态保留 unknown。模型回报取消只能证明该回答的服务状态 | `dataagent_standard/voice_stream.py:209–259,555–574` |
| 自定义 O5 已报告排队，超过 3 秒未就绪 | 已有排队信号时等待 queue_done，全程受握手超时约束。静默直连保留 3 秒兼容等待。切换配置或关闭连接会取消旧排队任务。DGX 专用预设仍独立检查健康状态 | `dataagent_standard/voice_gateway.py:196–212,242–257`、`dataagent_standard/voice_api.py:115–135` |
| 已建立连接后模型中断 | 关闭旧麦克风，用户点「重新连接语音」后再次核对授权。保留当前分析、焦点与预览。旧音频和工具请求不重放。鉴权失败只写本地脱敏提示 | `web/collaborate.js:339–360,540–588`、`web/duplex.js:238–274` |

重启 DataAgent 服务后可从 SQLite 查看历史 Trace。临时分析、未采用预览、麦克风与模型连接均不自动恢复。重新进入已保存的分析即可继续。Trace 只保留允许的事件字段和上下文摘要，未新增原音、字幕原文、供应商会话标识、服务地址或密钥。

## 2. 实测与复跑

| 环境 | 证据 | 适用范围 |
|---|---|---|
| macOS ARM64 离线应用 | 3,393 个文件自检通过，归档 SHA-256 为 `4aac455027afe619f6225e4671acb524fb79d53d70d2ce12f72ed40a64a3fb10` | 本地测试包，没有发布 |
| DataAgent 与浏览器 | Python 275 项，安装包 Chrome 52 项，WebKit 语音和追踪 26 项，均通过 | 本机合成输入与回环服务。WebKit 测试使用匹配的 2405 引擎 |
| DGX Spark，MiniCPM-o-4_5-Q4_K_M | 连续四句合成中文，核对华东 2,310,893 元和 27.4%、华东按渠道分组、经销贡献 42.79%、静音后改为华南 1,877,020 元。浏览器收到 39,360 个输出采样点，峰值大于 0.01，24 kHz。通话名额在结束后 0.53 秒释放 | 真实模型与合成麦克风。本机中文离线听写用于提问，工作台本地计算。未测真人设备回声 |
| 同一分析连续两通 DGX | 关闭本机听写，接收模型复述，未确认执行。M1 和 M2 各自的 V1 分别播完 3,200 和 3,280 毫秒，随后静音未重复打断，名额分别在 0.13 和 0.67 秒释放 | 真实端点和浏览器 Web Audio，扬声器输出增益为零 |
| OpenAI Realtime | 覆盖握手、推理档位、工具调用和核验摘要回填、延迟截断、取消、重连与脱敏 | 本机模拟服务。真实密钥、额度、模型支持的推理档位与端到端效果待实测 |
| 100 次本地交互与 100 次乱序改口 | 选区反馈、预览反馈和停播后下一帧确认队列清空的 P95 为 20.3、135.1、20.4 毫秒。旧结果没有覆盖新预览 | 本机合成测试，未计入网络、模型推理或真实声学延迟 |

从 [standard](../../../standard/) 目录复跑。浏览器默认测试源码，设置 `DATAAGENT_TEST_LAUNCHER` 为解压目录的 `start.sh` 绝对路径可验证安装包。

```sh
.venv/bin/python -m pytest
DA_BROWSER_CHANNEL=chrome .venv/bin/python -m pytest tests/browser*.py
DA_BROWSER=webkit .venv/bin/python -m pytest tests/browser_duplex.py tests/browser_traces.py tests/browser_voice.py
DA_BROWSER_CHANNEL=chrome .venv/bin/python -m pytest -s tests/benchmark_skylive.py
```

DGX 实机复核需本机隧道已连接、模型空闲和中文听写可用。下列第二条命令将发送合成语音并占用一个会话名额。双连接场景可按 [SkyLive 使用说明](../../../standard/README.md) 在同一分析中连续开关两次通话，每次待播放完成后静音。

```sh
curl --noproxy '*' --max-time 5 http://127.0.0.1:8045/health
DATAAGENT_DGX_LIVE=1 DA_BROWSER_CHANNEL=chrome .venv/bin/python -m pytest -s tests/dgx_live.py
```

## 3. 积木选择与升级条件

截至 2026-12-17，已复查 MintHub 与上游远端。主干为 `agent-kernel@f41fbee0f6ab47bada66b164f630365b02d4e349`，双工候选分支 `codex/session-release-1217` 为 `agent-kernel@208231a152d7ec5abffb0932c1221060ea51be8d`。下表候选版本均来自后者的清单。身份契约以 `kernel/iface/src/session/inspection.rs:100–108,150–162` 和 `products/iface-identity/session/mint.toml` 为准。

| 组件 | 当前使用或已发布 | 升级时一起核对 |
|---|---|---|
| 会话主包 | 应用固定 `agentcpm/session@0.1.4`，MintHub 最新正式包 `0.1.6` | `agentcpm/session@0.1.7-rc.2` 仍为源码候选。见 `kernel/session/mint.toml:1–34` |
| 会话组件 | 当前未独立装配候选组件 | 主包统一装配 `session-state@0.1.13-rc.6`、`model-session@0.1.11-rc.7`、`session-projection@0.1.12-rc.8`，避免应用各自选择版本 |
| 接口与宿主 | 应用锁定 `agentcpm/iface@0.1.16`、`iface/session@0.1.17`、Mint Core `0.1.84-std` | SDK 和身份包 `agentcpm/iface@0.1.19`、`iface/session@0.1.19`，配套源码 `agentcpm/host@0.1.17-rc.1` 或其对应预编译 `agentcpm/kernel@0.1.2-rc.4`。以最终交付的宿主实际能力为准 |
| 双工适配 | DataAgent 直连 DGX O5 v4 和 OpenAI Realtime | 已发布 `agentcpm/model-duplex@0.2.8` 未含本次 O5 排队修复。等待带修复的新制品，核对摘要、协议和工厂绑定。见 `kernel/packages/model-duplex/README.md:59–68` |

**本次保留原锁文件。** 在临时目录复制 `mint.toml`、`mint.lock` 执行 `mint lock`，原配置保持 27 个包。以下改动仅作依赖解析实验。

1. 只改 Session 到 0.1.6，现有 env、env-core、exec-local、runtime 要求 `iface/env=0.1.8`，新 Session 要求 `0.1.11`。
2. 再改 env 到 0.1.2 后，`authz-gate@0.1.11` 和 `runtime@0.1.4` 分别要求 `iface/policy=0.1.14` 和 `0.1.15`。
3. 指定 Session 候选版时，当前 MintHub 没有该版本。避免手改锁文件或将源码快照冒充发布制品。仅修改依赖也无法让 Host 接管现有直连 WebSocket。

## 4. 后续迁移与回退

1. **先验收成套 Host。** 在隔离项目中复验上述包的实际可解析版本、macOS 与 Linux 两套锁和摘要。若与 Studio 的通用依赖仍冲突，可先独立运行本机 Host。检查 `model.session_open`、`model.response_interrupt`、`model.playback_report` 和只读 `session.diagnose` 已开放，并分别协商模型会话和本地资源状态能力。
2. **一次只切一个模型。** 用户打开通话时选定直连或 Host 通道。FastAPI 负责已认证的本地控制连接，另开模型流订阅。浏览器仍负责实际采音和播放器回调。业务会话、模型会话、回答与分析操作、视图版本建立映射。Trace 读诊断接口，避免抢占单消费者的双工媒体流。见 `kernel/session/README.md:124–167`。
3. **打断和恢复分别验收。** 旧连接的回执只关联原回答，重试用原幂等键和序号。后端停算未知时不能据此判定连接可继续。在候选 Host 的模拟后端中，曾复现提交已受理后返回 `input_dropped`。恢复前先核对模型会话状态、输入交付及资源释放，必要时保留业务会话重开模型连接。显式提示重说，不自动重发原音或工具。
4. **切换门槛。** 两种协议都要通过同名回答、旧回执晚到、重复取消、播完后静音、排队切换、打断后立即接话、异常断线、新问题仅执行一次、摘要授权、脱敏及实际名额释放。静音和扬声器停播不能代替后端取消证据。
5. **回退。** 任一项未通过，先关停该模型的新通道，再让用户从原分析重新确认直连。全程保留当前结果与 Trace，不双发麦克风数据。DataAgent 继续负责数据权限、选区、上下文管理、结果核验、回退与采用。
