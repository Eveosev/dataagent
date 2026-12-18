"""Resolve per-task context, save immutable results, and route review-only live jobs."""

import calendar
import json
import re
from pathlib import Path

from . import compute, discovery, intent, table_questions
from .common import Problem, encode, now, stop, title, uid
from .sources import parse

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def sample_info():
    return json.loads((EXAMPLES / "examples.json").read_text())


def import_sample(store, db, index):
    if not 0 <= index < len(sample_info()):
        stop("找不到这个示例。")
    example = sample_info()[index]
    found = db.execute("SELECT id FROM projects WHERE example=?", (str(index),)).fetchone()
    if found:
        return found[0]
    pid = store.create_project(db, example["name"], str(index))
    p = store.session(db, pid)
    items = []
    for name in example["sources"]:
        data = (EXAMPLES / name).read_bytes()
        if name in example.get("discovery", {}) and discovery.VERSION:
            content = discovery.local(
                p.host, name, data, example["discovery"][name], "示例项目资料分析"
            )
        else:
            content = parse(p.host, name, data)
        for asset in content:
            key, _ = p.store_snapshot(asset)
            items.append(key)
    if "linked" in example:
        i, j, k = example["linked"]
        a, b = items[i], items[j]
        p.relate(a, b, k, k, True, {a: 1, b: 1})
    active = None
    for i, (name, q) in enumerate(example["chats"]):
        question = re.sub(r"@(\d+)", lambda m: "⟪" + items[int(m[1])] + "⟫", q)
        tid = p.new_task(name)
        active = active or tid
        raw, answer = respond(p, tid, question)
        if answer["kind"] == "clarify":
            stop("内置示例无法执行，请检查资料和组件版本。")
        turn = append(p, tid, raw, answer)
        if example.get("saved") == i:
            save_report(p, turn, name)
    db.execute(
        "UPDATE projects SET layout=? WHERE id=?",
        (encode({"openTask": active, "firstAsset": items[0]}), pid),
    )
    return pid


def context(p, task):
    row = p.db.execute(
        "SELECT answer FROM turns WHERE task=? AND project=? ORDER BY rowid DESC LIMIT 1",
        (task, p.pid),
    ).fetchone()
    return json.loads(row[0]) if row else None


PICKED = re.compile(
    r"^(?:请|只看|只算|就|对)?(这一?组|这个分组|选中的分组|这张图|这个结果)(?:的)?[，,、\s]*"
)


def selected_context(p, task, question, focus):
    """Resolve a deictic reference before a new preview retires its predecessor."""
    if not focus or any(x in question for x in ("@", "＠", "⟪")):
        return None
    hit = PICKED.match(question.strip())
    if not hit:
        return None
    row, answer = p.entry(focus.turn, focus.preview)
    if (
        row["task"] != task
        or answer["kind"] != "analysis"
        or (focus.preview and row["status"] != "ready")
        or p.stale(answer)
    ):
        stop("选中的结果已变化，或属于其他任务。请重新选择。", 409)
    picked = {"term": hit[1], "turn": focus.turn}
    if hit[1] not in ("这张图", "这个结果"):
        if (
            not focus.grouped
            or not answer["plan"]["group"]
            or not any(v["label"] == focus.group for v in answer["values"])
        ):
            stop("请在本任务的图表或结果表格中选择一组。", 409)
        picked["label"] = focus.group
    return dict(answer, _picked=picked)


def group_conditions(space, prior, value):
    key = prior["group"]
    bucket = prior["bucket"]

    def condition(cmp, v):
        return {"key": key, "cmp": cmp, "value": v}

    if value is None:
        return [condition("empty", "")]
    if not bucket:
        if space.kinds[key] == "date" and len(value) > 10:
            stop("精确到时分秒的分组请先改用按日汇总。")
        return [condition("=", value)]
    if bucket == "day":
        return [condition("=", value)]
    year = int(value[:4])
    if bucket == "quarter":
        begin = int(value[-1]) * 3 - 2
        last = begin + 2
    elif bucket == "month":
        begin = last = int(value[5:7])
    else:
        begin, last = 1, 12
    end = calendar.monthrange(year, last)[1]
    return [
        condition(">=", f"{year:04}-{begin:02}-01"),
        condition("<=", f"{year:04}-{last:02}-{end:02}"),
    ]


def respond(
    p,
    task,
    question,
    *,
    ids=None,
    plan=None,
    versions=None,
    model=False,
    replay=None,
    preview_context=None,
    reply_to=None,
    complete_plan=None,
):
    p.task(task)
    if not question.strip() or len(question) > 10_000:
        stop("问题为空或过长。")
    raw, selected, text = intent.mentions(question, p.assets.values())
    if ids is not None and (not ids or len(ids) > 20 or len(set(ids)) != len(ids)):
        stop("请核对引用的资料。")
    chosen = list(ids if ids is not None else selected)
    if ids is not None and selected and not set(selected) <= set(ids):
        stop("本次问题和分析条件引用了不同的资料。")
    for k in chosen:
        p.available(k)
    prior, reference, picked = None, None, None
    try:
        if not (chosen or plan or replay or preview_context is not None):
            decision = table_questions.reply(p, task, context(p, task), text, reply_to)
            if decision:
                return raw, decision
        elif reply_to:
            stop("请单独回复当前的口径问题。", 409)
        if replay:
            _, saved = p.entry(replay)
            if saved["kind"] not in ("analysis", "quotes", "profile", "empty"):
                stop("请从已完成的回答中发起重算。", 409)
            if selected and not set(selected).issubset(saved["used"]):
                stop("引用与待重算的资料不一致。", 409)
            prior = saved.get("plan")
            chosen = [k for k in saved["used"] if p.available(k)["type"] != "report"]
            text = saved.get("term", "") if saved["kind"] == "quotes" else ""
        reports = [p.available(k) for k in chosen if p.available(k)["type"] == "report"]
        if reports:
            if len(chosen) != 1:
                stop("请单独引用一份已保存的成果，或引用原始表重新计算。")
            report = reports[0]
            original = report["answer"]
            if not text or re.fullmatch(
                r"(?:查看|引用|复用|显示|打开|回顾|原结论|结果|总结|原结果|依据|来源|原始依据|继续|一下|成果|[？。?\s])+",
                text,
            ):
                return raw, dict(
                    original,
                    snapshot=report["id"],
                    used=list(dict.fromkeys([report["id"], *original["used"]])),
                )
            if p.stale(original) and not re.search("重算|最新|重新计算", text):
                stop("来源或关系已变化，请确认使用最新版本重算。", replay=report["turn"])
            prior = original.get("plan")
            reference = report["id"]
            chosen = [k for k in original["used"] if p.available(k)["type"] != "report"]
            text = re.sub("用最新数据|最新版本|重算|重新计算", "", text).strip()
            if original["kind"] == "quotes" and not text:
                text = original.get("term", "")
        if not chosen:
            last = preview_context if preview_context is not None else context(p, task)
            if last and last.get("used") and last["kind"] not in ("clarify", "proposal"):
                if p.blocked(last):
                    stop("上一轮资料已受限，请重新选择。", choices=True)
                chosen = [k for k in last["used"] if p.available(k)["type"] != "report"]
                prior = last.get("plan")
                picked = last.get("_picked")
                if picked:
                    text = PICKED.sub("", text, count=1)
                if p.stale(last):
                    stop("上一轮使用的版本已更新，请重新选择资料或从原回答重算。", choices=True)
            if not chosen:
                available = [
                    k for k, a in p.assets.items() if a["type"] != "report" and not a.get("blocked")
                ]
                if not available:
                    stop("请先导入文件或探查一个已授权的来源。", choices=True)
                if len(available) > 1 and not intent.OVERVIEW.fullmatch(text):
                    stop("项目里有多份资料，请用 @ 指明这次的分析对象。", choices=True)
                chosen = available

        if not picked and PICKED.match(text):
            stop("请先在当前任务点选图表或结果分组，再追问这一组。也可以直接填写筛选条件。")
        assets = [p.available(k) for k in chosen]
        locked = {k: p.available(k)["version"] for k in chosen}
        if versions is not None and any(versions.get(k) != v for k, v in locked.items()):
            stop("当前引用的版本已经变化，请刷新并重新核对来源。", 409)
        docs = [p.load(k) for k in chosen if p.available(k)["type"] == "doc"]
        tables = [a["id"] for a in assets if a["type"] == "table"]
        overview = intent.OVERVIEW.fullmatch(text)
        if len(docs) == len(assets):
            if plan or (
                not re.search("查找|检索|搜索|「", text)
                and re.search(r"平均|合计|求和|去重计数", text)
            ):
                stop("文档可以检索原文。计算指标需要明细表。")
            answer = compute.quotes(docs, "" if overview else text)
        elif docs and re.search("查找|检索|搜索", text) and not plan:
            answer = compute.quotes(docs, text)
        elif overview and not plan and not (prior and not text):
            answer = compute.overview(assets)
        elif any(a["type"] == "schema" for a in assets):
            stop("只有结构，缺少记录。请取得明细后再计算或关联。")
        else:
            if (
                not plan
                and not (prior and prior.get("filters"))
                and not picked
                and not replay
                and not reference
                and len(assets) == 1
                and len(tables) == 1
            ):
                answer = table_questions.inspect_table(p, tables[0], text)
                if answer:
                    return raw, dict(answer, used=chosen, versions=locked)
            space = p.space(tables)
            locked_filters = []
            if picked and "label" in picked:
                locked_filters = group_conditions(space, prior, picked["label"])
                prior = dict(
                    prior, bucket="", group="", filters=[*prior["filters"], *locked_filters]
                )
            if model:
                try:
                    connection = p.store.model.active()
                except ValueError:
                    stop("请先在设置中配置文本模型，或切回本机分析、手动选择条件。")
                proposed = intent.propose(space, text, prior, connection, complete_plan)
                answer = {
                    "kind": "proposal",
                    "title": "请核对模型建议的条件",
                    "summary": proposed.title,
                    "plan": proposed.model_dump(),
                    "ids": space.ids,
                }
            else:
                date_choice = (
                    {"field": assets[0].get("dateField")}
                    if len(assets) == 1 and not (picked or replay or reference)
                    else None
                )
                request = (
                    intent.validate(plan)
                    if plan is not None
                    else intent.validate(prior)
                    if not text and prior
                    else intent.extract(space, text, prior, date_choice=date_choice)
                )
                if request is None:
                    return raw, {
                        "kind": "date_question",
                        "title": "确认统计日期",
                        "summary": "这张表有多个日期字段。你想按哪一列统计？",
                        "options": date_choice["options"],
                        "datePlan": date_choice["plan"],
                        "used": chosen,
                        "versions": locked,
                    }
                if any(f not in request.model_dump()["filters"] for f in locked_filters):
                    stop("追问条件与选中的分组冲突。请重新点选，或直接指定新的范围。")
                answer = compute.calculate(p.host, space, request)
                if date_choice and date_choice.get("options"):
                    answer["dateBasis"] = {"field": date_choice["field"], "basis": "project"}
                if docs:
                    hints = compute.quotes(
                        docs, "「" + request.field + "」" if request.field else ""
                    )
                    answer.update(
                        hits=hints["hits"][:4], note="相关原文仅供核对，未改变本次计算公式。"
                    )
        answer.update(used=chosen, versions=locked)
        if reference:
            answer["basedOn"] = reference
        return raw, answer
    except Problem as exc:
        if exc.status != 400:
            raise
        if exc.info.get("link"):
            exc.info["resume"] = {"ids": chosen, "plan": plan, "model": model, "replay": replay}
        return raw, dict(
            kind="clarify",
            title="还需要确认",
            summary=str(exc),
            used=chosen,
            versions={k: p.available(k)["version"] for k in chosen},
            **exc.info,
        )


def append(p, tid, question, answer, *, live=False):
    task = p.task(tid)
    if p.blocked(answer):
        stop("引用的资料已经受限。", 403)
    if not answer.get("snapshot") and p.stale(answer):
        stop("计算期间资料或关系已变化，请重新核对后计算。", 409)
    table_questions.commit_rule(p, answer)
    turn = uid("r")
    p.db.execute(
        "INSERT INTO turns VALUES(?,?,?,?,?,?,?)",
        (p.pid, tid, turn, now(), question, encode(answer), int(live)),
    )
    if task["name"] == "新对话":
        name = intent.REF.sub(lambda m: p.available(m[1])["name"] + " ", question)
        name = " ".join(name.split())[:40]
        p.db.execute("UPDATE tasks SET name=? WHERE id=?", (name or "分析任务", tid))
    return turn


def save_report(p, turn, name):
    row, answer = p.entry(turn)
    if answer["kind"] not in ("quotes", "analysis", "profile") or answer.get("snapshot"):
        stop("请从原始回答保存已完成的分析。")
    for key, a in p.assets.items():
        if a["type"] == "report" and a.get("turn") == turn:
            return key
    data = {
        "type": "report",
        "name": title(name),
        "file": title(name),
        "origin": "report",
        "question": row["question"],
        "answer": answer,
        "turn": turn,
        "task": row["task"],
        "count": len(answer["used"]),
    }
    return p.store_snapshot(data)[0]


def preview_context(p, tid):
    """Keep follow-ups on this task's last review, even before adoption."""
    row = p.db.execute(
        "SELECT id FROM previews WHERE task=? AND project=? AND status='ready' ORDER BY rowid DESC LIMIT 1",
        (tid, p.pid),
    ).fetchone()
    if row:
        _, last = p.entry(row[0], True)
        return last
    return context(p, tid) or {}


def start_preview(p, tid, question):
    p.task(tid)
    job = uid("j")
    p.db.execute(
        """UPDATE previews SET status='superseded', question='', answer=NULL
        WHERE project=? AND task=? AND status IN ('running','ready','interrupted')""",
        (p.pid, tid),
    )
    p.db.execute(
        "INSERT INTO previews VALUES(?,?,?,?,?,NULL,'running',NULL)",
        (p.pid, tid, job, now(), question),
    )
    return job


def finish_preview(p, job, raw, answer):
    status = (
        "interrupted"
        if (not answer or p.blocked(answer) or (not answer.get("snapshot") and p.stale(answer)))
        else "ready"
    )
    p.db.execute(
        """UPDATE previews SET status=?,question=?,answer=?
                  WHERE project=? AND id=? AND status='running'""",
        (status, raw, encode(answer) if status == "ready" else None, p.pid, job),
    )


def adopt_preview(p, job):
    row, answer = p.entry(job, True)
    if row["status"] == "adopted":
        return row["adopted"]
    if row["status"] != "ready" or answer["kind"] not in ("analysis", "quotes", "profile", "empty"):
        stop("这次预览无法采用，请重新分析。", 409)
    turn = append(p, row["task"], row["question"], answer, live=True)
    p.db.execute("UPDATE previews SET status='adopted',adopted=? WHERE id=?", (turn, job))
    return turn
