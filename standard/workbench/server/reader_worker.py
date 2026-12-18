"""One-shot interpreter for generated extraction programs. Never eval/exec model text.

Only input-derived records and cells may flow to the output. Constants are valid
as column names, indexes or parser parameters, not as a source of records.
This module runs standalone with isolated Python, stdlib only, on pipes.
"""

import ast
import csv
import io
import json
import math
import re
import struct
import sys

MAX_RECORDS = 50_001
MAX_FIELDS = 256
MAX_CELL = 32_768
MAX_OUTPUT = 24 * 1024**2
MAX_WORK = 64 * 1024**2
CODECS = {
    "utf-8",
    "utf-8-sig",
    "utf-16",
    "utf-16-le",
    "utf-16-be",
    "gb18030",
    "gbk",
    "ascii",
    "big5",
    "shift_jis",
    "cp1252",
    "latin-1",
}


class Invalid(ValueError):
    pass


def check(ok, kind="syntax"):
    if not ok:
        raise Invalid(kind)


def read_csv(text, sep):
    check(type(text) is str and type(sep) is str and len(sep) == 1)
    check(text.count(sep) < 700000 and len(text) <= 8 * 1024**2, "limits")
    rows = []
    for row in csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True):
        check(len(row) <= MAX_FIELDS and len(rows) < MAX_RECORDS, "limits")
        if row:
            rows.append(row)
    return rows


def unpack_rows(fmt, data):
    check(type(fmt) is str and type(data) is bytes)
    check(re.fullmatch(r"[<>!][0-9xcbB?hHiIlLqQfds]{1,64}", fmt))
    check(all(int(n) <= MAX_FIELDS for n in re.findall(r"\d+", fmt)), "limits")
    rs = struct.Struct(fmt)
    check(0 < rs.size <= MAX_CELL and len(data) % rs.size == 0, "shape")
    width = len(rs.unpack(bytes(rs.size)))
    count = len(data) // rs.size
    check(0 < width <= MAX_FIELDS and count <= MAX_RECORDS and width * count <= 650000, "limits")
    return list(rs.iter_unpack(data))


def scalar(v):
    check(type(v) in (str, int, float, bool, type(None)), "shape")
    if type(v) is float:
        check(math.isfinite(v), "shape")
    if isinstance(v, str):
        check(len(v) <= MAX_CELL, "limits")
        check(not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", v), "encoding")
        v.encode("utf-8")
    return v


def unique(pairs):
    value = dict(pairs)
    check(len(value) == len(pairs), "shape")
    return value


class Interpreter:
    def __init__(self, code):
        self.budget = MAX_WORK
        self.expr = {}
        program = ast.parse(code)
        check(sum(1 for _ in ast.walk(program)) <= 512, "limits")
        for stmt in program.body:
            check(isinstance(stmt, ast.Assign) and len(stmt.targets) == 1)
            target = stmt.targets[0]
            check(isinstance(target, ast.Name))
            key = target.id
            check(key in ("records", "headers", "row", "line") and key not in self.expr)
            self.expr[key] = stmt.value
        check(set(self.expr) in ({"records", "headers", "row"}, {"records", "line"}))

    def charge(self, n):
        self.budget -= n
        check(self.budget >= 0, "limits")

    def arg(self, node):
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            value = self.arg(node.operand)
            check(type(value) is int)
            return -value
        check(isinstance(node, ast.Constant) and type(node.value) in (int, str, bytes))
        check(len(str(node.value)) <= 512, "limits")
        return node.value

    def expr_value(self, node, env, *, heading=False):
        # No general Python object/attribute access, arbitrary calls, iteration or operators.
        if isinstance(node, ast.Name):
            check(node.id in env)
            return env[node.id]
        if isinstance(node, ast.Constant) and heading:
            check(type(node.value) is str)
            return node.value
        if isinstance(node, (ast.List, ast.Tuple)):
            check("record" in env or heading)
            check(len(node.elts) <= MAX_FIELDS, "limits")
            return [self.expr_value(e, env, heading=heading) for e in node.elts]
        if isinstance(node, ast.Subscript):
            value = self.expr_value(node.value, env)
            check(type(value) in (str, bytes, list, tuple, dict))
            if isinstance(node.slice, ast.Slice):
                part = node.slice
                check(part.step is None)
                a = self.arg(part.lower) if part.lower else None
                b = self.arg(part.upper) if part.upper else None
                self.charge(len(value))
                return value[a:b]
            return value[self.arg(node.slice)]
        check(isinstance(node, ast.Call) and not node.keywords)
        if isinstance(node.func, ast.Attribute):
            value = self.expr_value(node.func.value, env)
            check(type(value) in (str, bytes))
            self.charge(len(value))
            method = node.func.attr
            args = [self.arg(a) for a in node.args]
            if method == "decode":
                check(type(value) is bytes and len(args) == 1 and args[0] in CODECS)
                return value.decode(args[0])
            if method in ("strip", "lstrip", "rstrip", "removeprefix", "removesuffix"):
                return getattr(value, method)(*args)
            if method == "splitlines":
                check(not args)
                check(
                    len(value) <= 4 * 1024**2
                    and value.count("\n" if isinstance(value, str) else b"\n") <= MAX_RECORDS,
                    "limits",
                )
                return value.splitlines()
            if method in ("split", "rsplit"):
                check(len(args) <= 2)
                limit = MAX_FIELDS if "record" in env else MAX_RECORDS
                sep = args[0] if args else None
                n = args[1] if len(args) == 2 else limit
                check(type(n) is int and 0 <= n <= limit)
                parts = getattr(value, method)(sep, n)
                check(len(parts) <= limit, "limits")
                return parts
            raise Invalid("syntax")
        check(isinstance(node.func, ast.Name))
        func = node.func.id
        args = node.args
        if func == "json" and len(args) == 1:
            text = self.expr_value(args[0], env)
            check(type(text) is str and len(text) <= 2 * 1024**2, "limits")
            self.charge(len(text))
            return json.loads(text, object_pairs_hook=unique)
        check(len(args) == 2)
        if func == "csv":
            value = self.expr_value(args[0], env)
            self.charge(len(value))
            return read_csv(value, self.arg(args[1]))
        if func == "unpack":
            pattern, data = self.arg(args[0]), self.expr_value(args[1], env)
            self.charge(len(data))
            return unpack_rows(pattern, data)
        if func == "match" and "record" in env:
            pattern, line = self.arg(args[0]), self.expr_value(args[1], env)
            check(type(pattern) is str and type(line) is str)
            check(len(line) <= MAX_CELL and len(pattern) <= 256, "limits")
            self.charge(len(line))
            matched = re.fullmatch(pattern, line)
            check(matched is not None and matched.groups(), "match")
            return matched.groups()
        raise Invalid("syntax")

    def run(self, data, codec):
        env = {"raw": data}
        if codec:
            check(codec in CODECS)
            env["text"] = data.decode(codec)
        records = self.expr_value(self.expr["records"], env)
        check(type(records) in (tuple, list), "shape")
        check(0 < len(records) <= MAX_RECORDS, "limits")
        is_table = "headers" in self.expr
        headers = self.expr_value(self.expr["headers"], env, heading=True) if is_table else []
        check(type(headers) in (tuple, list) and len(headers) <= MAX_FIELDS, "shape")
        check(
            not is_table
            or (headers and all(type(h) is str and scalar(h).strip() for h in headers)),
            "shape",
        )
        check(len({h.strip().casefold() for h in headers}) == len(headers), "shape")
        rows, anchors = [], []
        has_content = False
        for index, record in enumerate(records, 1):
            if type(record) in (bytes, str) and not record.strip():
                continue
            value = self.expr_value(self.expr["row" if is_table else "line"], {"record": record})
            if is_table:
                check(type(value) in (tuple, list) and len(value) == len(headers), "shape")
                value = [scalar(v) for v in value]
                has_content |= any(v is not None and str(v).strip() for v in value)
            else:
                check(type(value) is str, "shape")
                scalar(value)
                check(not value or value.splitlines() == [value], "shape")
                has_content |= bool(value.strip())
            self.charge(len(json.dumps(value, ensure_ascii=False)))
            rows.append(value)
            anchors.append(str(index))
            check(len(rows) <= 50_000 and len(rows) * len(headers) <= 650_000, "limits")
        check(rows and has_content, "empty")
        return {"headers": headers, "rows": rows, "anchors": anchors}


def main():
    if sys.platform != "win32":
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (4, 5))
        if sys.platform == "linux":
            resource.setrlimit(resource.RLIMIT_AS, (320 * 1024**2,) * 2)
    try:
        info = json.loads(sys.stdin.buffer.readline(48_000))
        data = sys.stdin.buffer.read(16 * 1024**2 + 1)
        check(0 < len(data) <= 16 * 1024**2 and len(info["code"]) <= 6000, "limits")
        result = Interpreter(info["code"]).run(data, info["codec"])
        output = json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
        check(len(output) <= MAX_OUTPUT, "limits")
        sys.stdout.buffer.write(output)
    except Invalid as exc:
        print(json.dumps({"error": str(exc)}))
    except (
        UnicodeError,
        LookupError,
        ValueError,
        TypeError,
        csv.Error,
        struct.error,
        re.error,
        SyntaxError,
        OverflowError,
        RecursionError,
        ArithmeticError,
        MemoryError,
    ):
        print('{"error":"parse"}')


if __name__ == "__main__":
    main()
