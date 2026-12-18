"""Expose an explicitly referenced saved calculation through the read-only CLI."""

from workbench.server.common import stop
from workbench.server.project_tools import _bound, _pick


def summary(project, asset_id, version):
    meta = _bound(project, asset_id, version)
    if meta["type"] != "report":
        stop("请选择已保存的分析成果。")
    answer = project.load(asset_id, meta["version"])["answer"]
    if project.blocked(answer):
        stop("成果依赖的资料授权已失效。", 403)
    if project.stale(answer):
        stop("来源版本或关联已变更，请在项目数据中核对原成果后重新计算。", 409)
    if answer["kind"] != "analysis":
        stop("此类成果需在项目资料页查看原始依据。")
    result = _pick(
        answer,
        (
            "kind",
            "title",
            "summary",
            "versions",
            "total",
            "values",
            "unit",
            "method",
            "matched",
            "overall",
        ),
    )
    result["verified"] = bool(answer.get("proof", {}).get("verified"))
    return {"id": asset_id, "version": meta["version"], "answer": result}
