"""Audio-only AgentCPM O5 v4, with an isolated preset for the DGX Spark bridge."""

import json
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from .duplex_settings import VoiceError

PROMPT = (
    "你是中文语音助手。请和用户连续对话，每次用户说完，都马上用“你问的是，”开头，"
    "用一句话重复刚才听到的内容。注意数据分析常用词“营收”和“渠道”。"
)
ACKNOWLEDGE = (
    "你是数据工作台的中文语音助手。每次用户说完，请用一句简短的中文确认收到，例如“好的，我来看看”。"
    "工作台负责计算并显示结果。不要报告任何数字、地名或分析结论，也不要声称已执行操作。"
)


def init_payload(config, dictation):
    prompt = ACKNOWLEDGE if dictation else PROMPT
    payload = {"protocol_version": "4", "mode": "full_duplex", "generate_audio": True}
    if config.protocol == "agentcpm-o5":
        return dict(payload, system_prompt=prompt)
    # Match the AgentCPM O5 v4 session.init contract, with no tools or video.
    payload.update(
        fc_duplex=True,
        system={"segments": [{"kind": "text", "text": prompt}], "tools": []},
        config={"decoding_policy": "constrained_decoding"},
    )
    if config.use_model_profile:
        payload["checkpoint_profile_id"] = config.model
    return payload


def check_health(config):
    """Use the same loopback tunnel. Never follow redirects, proxies or server-supplied URLs."""
    url = urlsplit(config.endpoint())
    connection = HTTPSConnection if url.scheme == "wss" else HTTPConnection
    http = connection(url.hostname, url.port, timeout=5)
    try:
        http.request("GET", "/health", headers={"Connection": "close"})
        response = http.getresponse()
        if response.status not in (200, 503):
            raise VoiceError("DGX Spark 健康检查失败，请核对本机端口和 /health 服务。")
        health = json.loads(response.read(16_384))
    except (OSError, HTTPException, UnicodeError, json.JSONDecodeError, RecursionError):
        raise VoiceError("无法连接 DGX Spark，请检查本机 SSH 隧道、端口和 /health 服务。") from None
    finally:
        http.close()
    if response.status != 200 or not isinstance(health, dict) or health.get("ready") is not True:
        raise VoiceError("DGX Spark 模型尚未就绪，请稍后重试。")
    if health.get("busy") is not False:
        raise VoiceError("DGX Spark 正被其他通话占用，请先结束已有通话再试。")
    if health.get("model") != config.model:
        raise VoiceError("模型名称与 DGX Spark 的 /health 不一致，请核对实时语音设置。")
    if health.get("mode") != "full_duplex":
        raise VoiceError("DGX Spark 尚未开启全双工语音。")
    if (
        health.get("input") != "mono f32le 16000 Hz"
        or health.get("output") != "mono f32le 24000 Hz"
    ):
        raise VoiceError(
            "DGX Spark 采样率或音频格式不符，需要 16 kHz 输入、24 kHz 输出的单声道 Float32。"
        )


class O5Units:
    """One ordered unit per input second, many units per utterance."""

    def __init__(self):
        self.index = -1
        self.source = None
        self.committed = False

    def translate(self, event):
        kind = event["type"]
        index = event.get("unit_index")
        if type(index) is not int or index < 0:
            return None
        if kind == "response.unit.started":
            source = event.get("input_id")
            if index > self.index and isinstance(source, str):
                self.index, self.source, self.committed = index, source, False
            return None
        if index != self.index or self.source is None:
            return None
        if kind == "response.unit.committed":
            self.committed = True
            return None
        if not self.committed:
            return None
        result = {"type": "response.output.delta", "input_id": self.source}
        if kind == "response.spoken.end":
            self.source = None
            if event.get("reason") in ("listen", "turn_eos"):
                return dict(result, kind="listen", completed=event["reason"] == "turn_eos")
            raise VoiceError("O5 返回了未知的语音结束事件。")
        if kind != "response.spoken.delta":
            return None
        steps = event.get("steps", [])
        if not isinstance(steps, list) or not all(
            isinstance(s, dict) and isinstance(s.get("text", ""), str) for s in steps
        ):
            raise VoiceError("O5 语音字幕格式不兼容。")
        result.update(kind="text", text="".join(s.get("text", "") for s in steps))
        if event.get("audio"):
            result.update(audio=event["audio"], sample_rate_hz=event.get("sample_rate", 24000))
        return result
