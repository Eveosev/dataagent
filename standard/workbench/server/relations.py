"""A link is directional. The left side defines one row of the result."""

from collections import Counter
from itertools import combinations

from .common import stop
from .sources import ID_NAME


def check(a, b, key, right_key):
    if a["id"] == b["id"] or a["type"] != "table" or b["type"] != "table":
        stop("关联需要两张不同的明细表。")
    for source, field in ((a, key), (b, right_key)):
        if field not in source["headers"] or field in source.get("unresolved", []):
            stop(f"「{source['name']}」中「{field}」不可用，请重新选择关联字段。")
    i = a["headers"].index(key)
    j = b["headers"].index(right_key)
    left = Counter(r[i] for r in a["rows"])
    right = Counter(r[j] for r in b["rows"])
    repeated = sum(n - 1 for value, n in right.items() if value)
    empty = left[""] + right[""]
    missed = [x for x in left if x and x not in right]
    matches = len(a["rows"]) - left[""] - sum(left[x] for x in missed)
    errors = []
    if repeated:
        errors.append(f"补充表的键有 {repeated} 条重复记录，关联会放大结果。")
    if empty:
        errors.append(f"两侧有 {empty} 个空键。")
    if missed:
        errors.append(f"主表有 {len(a['rows']) - matches - left['']} 行无法匹配。")
    return {
        "a": a["id"],
        "b": b["id"],
        "key": key,
        "rightKey": right_key,
        "versions": {a["id"]: a["version"], b["id"]: b["version"]},
        "cardinality": "1:1" if len(left) == len(a["rows"]) else "N:1",
        "matched": matches,
        "total": len(a["rows"]),
        "empty": empty,
        "repeated": repeated,
        "sampleMissing": missed[:4],
        "sampleDuplicates": [k for k, v in right.items() if v > 1][:4],
        "valid": not errors,
        "rule": " ".join(errors) or "补充表的键唯一，主表每行都能匹配一条记录。",
    }


def candidates(assets, links):
    """Use profiles for proposals. Full checks require reading the selected two versions."""
    eligible = [a for a in assets if a["type"] in ("table", "schema") and not a.get("blocked")]
    connected = {frozenset((edge["a"], edge["b"])) for edge in links}
    for a, b in combinations(eligible, 2):
        if frozenset((a["id"], b["id"])) in connected:
            continue
        shared = [x for x in a["headers"] if x in b["headers"]]
        if not shared:
            continue
        keys = {
            s["id"]: {c["name"] for c in s.get("columns", []) if c["candidate"]} for s in (a, b)
        }
        key = max(
            shared,
            key=lambda k: (bool(ID_NAME.search(k)), any(k in values for values in keys.values())),
        )
        if key in keys[a["id"]] and key not in keys[b["id"]]:
            a, b = b, a
        yield {
            "id": f"guess_{a['id']}_{b['id']}",
            "a": a["id"],
            "b": b["id"],
            "key": key,
            "rightKey": key,
            "guess": True,
            "valid": False,
            "rule": "同名字段，尚未核对业务含义和匹配情况。",
        }


def join(sources, edge=None):
    if not sources or any(a["type"] != "table" for a in sources):
        stop("需要可读取的明细表。仅有表结构时不能计算。")
    if len(sources) > 2:
        stop("请选择一张主表和至多一张补充表。")
    a = sources[0]
    fields, profiles = list(a["headers"]), list(a["columns"])
    unresolved = set(a.get("unresolved", []))
    if len(sources) == 1:
        return Space(
            [a], fields, profiles, [(i, None, r) for i, r in enumerate(a["rows"])], None, unresolved
        )
    if not edge or not edge.get("valid") or edge.get("guess"):
        stop("请先核对这两张表的关联字段、方向和每一行的含义。", link=True)
    if any(edge["versions"].get(x["id"]) != x["version"] for x in sources):
        stop("来源已更新，请重新核对关联。", link=True)
    a, b = sorted(sources, key=lambda s: s["id"] != edge["a"])
    key, right_key = edge["key"], edge["rightKey"]
    audited = check(a, b, key, right_key)
    if not audited["valid"]:
        stop(audited["rule"], link=True)
    fields, profiles = list(a["headers"]), list(a["columns"])
    unresolved = set(a.get("unresolved", []))
    ai, bi = a["headers"].index(key), b["headers"].index(right_key)
    index = {r[bi]: i for i, r in enumerate(b["rows"])}
    extra = []
    for j, (k, profile) in enumerate(zip(b["headers"], b["columns"], strict=True)):
        if key == k == right_key:
            continue
        name = k
        while name.casefold() in {x.casefold() for x in fields}:
            name = b["name"] + "." + name
        if k in b.get("unresolved", []):
            unresolved.add(name)
        extra.append(j)
        fields.append(name)
        profiles.append(dict(profile, name=name))
    rows = []
    for i, r in enumerate(a["rows"]):
        j = index[r[ai]]
        rows.append((i, j, r + [b["rows"][j][col] for col in extra]))
    return Space([a, b], fields, profiles, rows, edge, unresolved)


class Space:
    def __init__(self, sources, fields, profiles, rows, edge, unresolved):
        self.sources = sources
        self.fields = fields
        self.profiles = profiles
        self.rows = rows
        self.edge = edge
        self.unresolved = unresolved
        self.ids = [a["id"] for a in sources]
        self.kinds = {c["name"]: c["kind"] for c in profiles}

    def index(self, field):
        if field not in self.fields:
            stop(f"「{field}」不在当前字段中，请重新核对分析条件。")
        if field in self.unresolved:
            stop(f"「{field}」存在错误值或公式未缓存，请在 Excel 重新计算后更新。")
        return self.fields.index(field)
