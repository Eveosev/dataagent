"""Local, explicitly requested recovery of malformed or unfamiliar text exports."""

import csv
import re
from pathlib import Path

from . import sources
from .common import stop

SEPARATORS = (
    ("竖线|竖杠|管道|\\|", "|"),
    ("制表|tab|\\\\t", "\t"),
    ("分号|;", ";"),
    ("逗号|,", ","),
    ("空格", " "),
    ("冒号|:", ":"),
)


def try_local(host, name, data, hint):
    """Only called after native format and permission checks. No model or code execution."""
    sep = next((s for pattern, s in SEPARATORS if re.search(pattern, hint, re.IGNORECASE)), None)
    if not sep and not re.search("换行|每行|逐行|按行|纯文本", hint):
        return None
    text = sources.decode(data)
    stem = Path(name).stem
    if sep:
        try:
            table = sources.delimited(host, stem, text, sep)
        except csv.Error:
            stop("分隔符或引号与文件内容不匹配，请核对后重试。", 422)
        if len(table["headers"]) < 2:
            stop("按这个分隔符没有拆出多个字段，请核对分隔符。", 422)
        asset = table
    else:
        asset = sources.document(stem, text)
    return sources.decorate([asset], name, "upload")[0]
