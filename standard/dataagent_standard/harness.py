"""Use FDE Harness for observation, evidence and retrieval, never for auto-approval."""

import json
import re
from hashlib import sha256
from pathlib import Path

try:
    from fde_harness.api import VERSION, invoke
    from fde_harness.errors import FDEError
except ModuleNotFoundError as missing:
    if missing.name != "fde_harness":
        raise
    VERSION = None


class EvidenceError(ValueError):
    pass


class Harness:
    def __init__(self, home: Path):
        self.home = home / "field"

    def _workspace(self, source):
        if not re.fullmatch(r"[0-9a-f]{32}", source["id"]):
            raise EvidenceError("数据快照 ID 无效")
        return self.home / source["id"]

    @staticmethod
    def _verify(root, receipt, inventory):
        # This is an FDE handoff of the field catalogue only, never of the business population.
        if (
            not receipt
            or receipt["outcome"] != "ready"
            or receipt["coverage"][0]["level"] != "file"
            or len(receipt["artifact_refs"]) != 1
        ):
            raise EvidenceError("字段目录尚未通过 FDE 文件级核验")
        ref = receipt["artifact_refs"][0]
        artifact = Path(ref["path"])
        if (
            not artifact.is_file()
            or artifact.is_symlink()
            or not artifact.resolve().is_relative_to(root)
        ):
            raise EvidenceError("字段目录交接物不可读")
        raw = artifact.read_bytes()
        if sha256(raw).hexdigest() != ref["sha256"] or json.loads(raw) != json.loads(
            inventory.read_bytes()
        ):
            raise EvidenceError("字段目录交接物已变化，请重新导入")
        return {
            "outcome": "ready",
            "coverage": "file",
            "sha256": ref["sha256"],
            "revision": receipt["revision"],
        }

    def observe(self, source):
        if not VERSION:
            return None
        root = self._workspace(source)
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        # Mirror the catalogue only. FDE material must never contain samples or raw values.
        fields = [
            {k: c[k] for k in ("name", "kind", "rows", "missing", "distinct")}
            for c in source["columns"]
        ]
        payload = json.dumps(fields, ensure_ascii=False, indent=2).encode()
        inventory = root / "inventory.json"
        if inventory.exists() and inventory.read_bytes() != payload:
            raise EvidenceError("FDE 清单与数据快照不一致，需要重新导入")
        if not inventory.exists():
            inventory.write_bytes(payload)
        try:
            state = invoke(
                "work_start",
                root,
                {
                    "request_key": source["id"],
                    "goal": "核对分析数据的字段与记录范围",
                    "acceptance": [
                        {
                            "id": "fields",
                            "kind": "records",
                            "source_refs": [inventory.name],
                            "required_fields": list(fields[0]),
                            "description": "分析字段清单的完整性与字段结构",
                        }
                    ],
                },
            )
            work_id = state["work_id"]
            if not state.get("evidence"):
                state = invoke(
                    "observe_import",
                    root,
                    {
                        "coverage": "file",
                        "path": inventory.name,
                        "work_id": work_id,
                        "expected_revision": state["revision"],
                    },
                )
            evidence = state["evidence"][-1]["id"]
            report = invoke(
                "work_assess",
                root,
                {
                    "work_id": work_id,
                    "revision": state["revision"],
                    "proposed_findings": [{"acceptance_id": "fields", "evidence_refs": [evidence]}],
                },
            )
            claim = (
                f"此快照共 {len(fields)} 个字段，{source['rows']} 条记录。字段包括 "
                + "、".join(c["name"] for c in fields[:8])
            )
            card = invoke(
                "knowledge_record",
                root,
                {
                    "work_id": work_id,
                    "subject": "数据字段清单",
                    "claim": claim,
                    "use_when": "选择分析字段和核对来源",
                    "applies_to": source["id"],
                    "evidence_refs": [evidence],
                    "basis": "observed",
                    "request_key": source["schema"],
                    "recheck_when": "更新数据来源或变更表结构",
                },
            )
            receipt = invoke(
                "handoff", root, {"work_id": work_id, "expected_revision": report["revision"]}
            )
            handoff = self._verify(root, receipt, inventory)
            return {
                "version": VERSION,
                "work_id": work_id,
                "evidence": evidence,
                "handoff": handoff,
                "inventory": sha256(payload).hexdigest(),
                "knowledge_id": card["knowledge_id"],
                "revision": card["revision"],
                "claim": card["claim"],
            }
        except FDEError as exc:
            raise EvidenceError(f"FDE 观测失败（{exc.code}），请检查工作区权限及文件名") from exc

    def adopt(self, source, question, item):
        obs = source.get("fde")
        if not obs:
            return None
        if not VERSION:
            raise EvidenceError("该数据源已绑定 FDE，请恢复一致版本的 Harness 再分析")
        root = self._workspace(source)
        inventory = root / "inventory.json"
        if (
            not inventory.is_file()
            or sha256(inventory.read_bytes()).hexdigest() != obs["inventory"]
        ):
            raise EvidenceError("FDE 来源清单缺失或变化，暂停复用。请重新导入该数据源")
        try:
            if obs.get("handoff"):
                work = invoke("work_show", root, {"work_id": obs["work_id"]})
                if self._verify(root, work.get("handoff"), inventory) != obs["handoff"]:
                    raise EvidenceError("字段清单的交接版本已变化")
            items = invoke("knowledge_recall", root, {"goal": question, "terms": ["数据字段清单"]})[
                "items"
            ]
            ref = {k: obs[k] for k in ("knowledge_id", "revision", "work_id")}
            card = invoke("knowledge_resolve", root, ref)
            if card["applies_to"] != source["id"] or card["claim"] != obs["claim"]:
                raise EvidenceError("FDE 知识与当前快照不匹配")
            invoke("knowledge_adopt", root, {**ref, "item_key": item})
            return dict(
                **ref,
                found=any(row["knowledge_id"] == ref["knowledge_id"] for row in items),
                evidence=obs["evidence"],
            )
        except FDEError as exc:
            raise EvidenceError(f"原始 FDE 证据已不可用（{exc.code}），请重新导入后再试") from exc
