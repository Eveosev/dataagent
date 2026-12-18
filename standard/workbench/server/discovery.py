"""Only explicit local grants or pre-authorized FDE projects are searchable."""

import csv
import hashlib
import io
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .common import digest, filename, stop
from .sources import MAX_ROWS, decorate, document, parse, table

try:
    from fde_harness.api import VERSION, invoke
    from fde_harness.errors import FDEError
    from fde_harness.source_policy import change
    from fde_harness.sources.common import MAX_BYTES as FDE_MAX_BYTES
except ImportError:
    VERSION = None


def require():
    if not VERSION:
        stop("当前环境没有 FDE Harness，请运行 standard/tools/components.py 安装锁定组件。", 503)


def pages(root, command, args, *, maximum=MAX_ROWS):
    start, items = 0, []
    while True:
        page = invoke(command, root, {**args, "offset": start, "limit": 50})
        items.extend(page["items"])
        if len(items) > maximum:
            stop(f"探查超出 {maximum:,} 条的上限，请缩小范围后再试。")
        cursor = page.get("next_offset")
        if cursor is None:
            return page, items
        if cursor <= start:
            stop("探查结果缺少连续的分页记录。")
        start = cursor


def discover(root, query=""):
    require()
    try:
        _, cards = pages(root, "source_discover", {"query": query} if query else {}, maximum=1000)
        return cards
    except (FDEError, OSError):
        stop("无法探查所选项目，请核对 FDE 项目授权和目录。", 403)


def _read(root, card, fields):
    spec = {k: card[k] for k in ("source_id", "revision")}
    if "query" in card["capabilities"]:
        allowed = card["coverage"].get("fields") or []
        selected = fields or allowed
        if not selected or not set(selected) <= set(allowed):
            stop("所选字段超出 FDE 授权。", 403)
        result, values = pages(root, "source_query", {**spec, "filters": {}, "fields": selected})
        if result["coverage"].get("has_more_at_source"):
            stop("来源存在未读取的记录，请选择可完整读取的范围。")
    else:
        if fields:
            stop("文档与结构按文件授权。")
        result, values = pages(root, "source_open", spec)
    receipt = {
        k: result.get(k)
        for k in (
            "source_id",
            "revision",
            "policy_digest",
            "digest",
            "path",
            "format",
            "read_at",
            "purpose",
        )
    }
    receipt.update(
        engine=f"fde-harness {VERSION}",
        fields=result.get("fields", []),
        coverage=result["coverage"]["extent"],
    )
    return values, receipt


def _csv_bytes(asset, fields):
    """Never write an ungranted column to the temporary source, even during registration."""
    headers = asset["headers"]
    if not fields or len(set(fields)) != len(fields) or not set(fields) <= set(headers):
        stop("请明确选择本表允许探查的字段，字段不能重复或超出范围。", 403)
    if len(fields) > 64:
        stop("FDE 每次最多授权 64 个字段，请减少勾选的字段。", 413)
    indices = [headers.index(key) for key in fields]
    buffer = io.BytesIO()
    with io.TextIOWrapper(buffer, encoding="utf-8", newline="", write_through=True) as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        for row in asset["rows"]:
            writer.writerow([row[i] for i in indices])
            if buffer.tell() > FDE_MAX_BYTES:
                stop("授权字段转换为表格后超过 FDE 的 8 MB 限制，请减少字段或拆分记录。", 413)
        return buffer.getvalue()


def _quote_identifier(value):
    return '"' + value.replace('"', '""') + '"'


def _normalized(asset, fields):
    if asset["type"] == "table":
        return "csv", _csv_bytes(asset, fields)
    if fields:
        stop("文档与结构按文件授权。")
    if asset["type"] == "doc":
        return "txt", "\n".join(asset["lines"]).encode()
    if asset["type"] == "schema":
        # Use only parsed declarations, never the original SQL, statements or row data.
        name = _quote_identifier(asset.get("sheet", asset["name"]))
        columns = ", ".join(_quote_identifier(k) + " " + spec for k, spec in asset["cols"])
        return "sql", f"CREATE TABLE {name} ({columns});".encode()
    stop("未能从文件中识别出表格、文档或结构，请核对解析结果。", 422)


def _projected_table(host, asset, fields, query_fields, values):
    rows = []
    indices = [asset["headers"].index(key) for key in fields]
    if len(values) != len(asset["rows"]):
        stop("FDE 读取的记录数与授权范围不一致，请重新探查。", 422)
    for source, record in zip(asset["rows"], values, strict=True):
        row = [record["row"].get(k) for k in query_fields]
        if row != [source[i] for i in indices]:
            stop("FDE 读取的内容与授权字段不一致，请重新探查。", 422)
        rows.append(row)
    unresolved = [k for k in asset.get("unresolved", []) if k in fields]
    # Free-form warnings and profiles may contain values of excluded columns.
    if len(fields) == len(asset["headers"]):
        warnings = asset.get("warnings", [])
    else:
        warnings = []
        if asset.get("reader", {}).get("kind") == "ai":
            warnings.append("请核对提取的字段、记录数和样例。")
        if asset.get("sheet"):
            warnings.append("按工作表中的缓存值读取，未重新计算公式。")
        if unresolved:
            warnings.append("公式缺少缓存或单元格有错误，已限制计算字段：" + "、".join(unresolved))
    return table(
        host,
        asset["name"],
        fields,
        rows,
        asset["anchors"],
        warnings=warnings,
        unresolved=unresolved,
    )


def _projected_document(asset, values):
    # FDE omits blank lines and returns long lines as several bounded passages.
    # Verify the round trip before restoring the source's page/paragraph anchors.
    opened = []
    for record in values:
        if part := re.fullmatch(r"line:(\d+):chars:(\d+)-(\d+)", record["locator"]):
            start, end = int(part[2]), int(part[3])
            if not start:
                opened.append("")
            if not opened or start != len(opened[-1]) or end - start != len(record["text"]):
                stop("文档片段不连续，请重新探查。", 422)
            opened[-1] += record["text"]
        else:
            opened.extend(record["text"].splitlines())
    if opened != [line for line in asset["lines"] if line.strip()]:
        stop("FDE 读取的正文与授权文档不一致，请重新探查。", 422)
    item = document(asset["name"], "\n".join(asset["lines"]) + "\n", asset["anchors"])
    if asset.get("warnings"):
        item["warnings"] = asset["warnings"]
    return item


def project_local(host, asset, fields, purpose):
    """Pass one parsed selection through a real local FDE grant and read receipt."""
    require()
    name = filename(asset["file"])
    ext, data = _normalized(asset, fields)
    if len(data) > FDE_MAX_BYTES:
        stop("转换后的内容超过 FDE 的 8 MB 限制，请拆分来源。", 413)
    # FDE interprets leading '/' as a JSON Pointer, even for literal CSV headers.
    query_fields = [
        "/" + k.replace("~", "~0").replace("/", "~1") if k.startswith("/") else k for k in fields
    ]
    path = "input/" + digest([name, asset.get("sheet")])[:24] + "." + ext
    rule = {"path": path, "title": Path(name).stem[:100], "purpose": purpose}
    if query_fields:
        rule["fields"] = query_fields
    try:
        with TemporaryDirectory(prefix="da-grant-") as folder:
            root = Path(folder).resolve()
            (root / "input").mkdir()
            (root / path).write_bytes(data)
            change(root, "grant", rule)
            invoke("source_register", root, {"path": path})
            card = next(x for x in discover(root) if x["path"] == path)
            values, receipt = _read(root, card, query_fields)
    except FDEError as exc:
        if exc.code == "source_limit":
            stop(
                "授权内容超过 FDE 容量。请拆分文件或精简字段，单次最多 16,000 个片段，每个片段最多 8 KB。",
                413,
            )
        if exc.code == "invalid_input":
            stop("FDE 未接受授权。请检查用途与字段名，并取消勾选密码、令牌等凭证字段。", 403)
        stop("FDE 未能读取授权内容，请核对预览中的字段和记录。", 422)
    except (OSError, StopIteration, KeyError):
        stop("FDE 未能核实本机临时来源，请重试。", 422)

    # The receipt covers only the normalized projection that FDE actually read.
    if (
        receipt["digest"] != hashlib.sha256(data).hexdigest()
        or receipt["fields"] != query_fields
        or receipt["path"] != path
        or not values
    ):
        stop("FDE 凭据与选定的内容不一致，请重新探查。", 422)
    receipt.update(mode="local", selectedPath="input/" + name, normalized=True)
    if query_fields != fields:
        receipt.update(queryFields=query_fields, fields=fields)
    if asset["type"] == "table":
        item = _projected_table(host, asset, fields, query_fields, values)
    elif asset["type"] == "doc":
        # Only whole-document grants permit restoring blank lines and original locators.
        if receipt["format"] != "text" or receipt["coverage"] != "file":
            stop("未取得完整文档的授权，请重新探查。", 403)
        item = _projected_document(asset, values)
    else:
        if receipt["format"] != "ddl" or receipt["coverage"] != "structure":
            stop("FDE 未能核实建表结构，请核对声明。", 422)
        item = {k: asset[k] for k in ("type", "name", "headers", "cols", "count")}
    if "sheet" in asset:
        item["sheet"] = asset["sheet"]
    if asset.get("reader"):
        item["reader"] = {
            k: asset["reader"][k]
            for k in ("kind", "model", "attempts", "codeHash")
            if k in asset["reader"]
        }
    decorate([item], name, "fde", receipt)
    item["name"] = asset["name"]
    return item


def local(host, name, data, fields, purpose):
    require()
    return [project_local(host, a, fields, purpose) for a in parse(host, name, data)]


def from_registry(host, root, source_id, revision, fields):
    """Existing grants may only be accessed via FDE, never by opening a registry path."""
    require()
    card = next((x for x in discover(root) if x["source_id"] == source_id), None)
    if not card or card["revision"] != revision:
        stop("FDE 来源已变更或撤权，请重新探查。", 409)
    name = filename(Path(card["path"]).name)
    stem = Path(name).stem
    try:
        values, receipt = _read(root, card, fields)
    except (FDEError, OSError):
        stop("无法读取所选 FDE 来源。请重新探查并核对字段授权。", 403)
    receipt.update(mode="registry", registry=digest(str(root)))
    if "query" in card["capabilities"]:
        selected = receipt["fields"]
        item = table(
            host,
            stem,
            selected,
            [[v["row"].get(f) for f in selected] for v in values],
            [v["locator"] for v in values],
        )
    elif card["format"] == "ddl":
        # External grants expose declaration counts only, never the underlying DDL.
        item = {
            "type": "schema",
            "name": stem,
            "headers": [],
            "cols": [],
            "count": 0,
            "warnings": ["来源只授权了结构摘要，无法查看字段和数据行。"],
        }
    else:
        lines, anchors = [], []
        for v in values:
            part = v["text"].splitlines()
            m = re.fullmatch(r"lines:(\d+)(?:-\d+)?", v["locator"])
            lines.extend(part)
            anchors.extend([str(int(m[1]) + j) if m else v["locator"] for j in range(len(part))])
        item = document(stem, "\n".join(lines), anchors)
    return decorate([item], name, "fde", receipt)
