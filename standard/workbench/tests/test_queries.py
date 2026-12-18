"""End-to-end deterministic checks with independent expected values, including row evidence."""

import csv
import io
import random
import statistics
from collections import defaultdict

import pytest

from workbench.server import compute, intent, service
from workbench.server.common import Problem


def formulas(rng, k):
    code = str(rng.randrange(1000, 9999))
    day, cat, person, val = ["日期" + code, "分组" + code, "样本" + code, "读数" + code]
    heads = [cat, val, day, person]
    rng.shuffle(heads)
    table = [
        {
            day: f"2026-10-{rng.randrange(1, 8):02}",
            cat: rng.choice(["靛", "青", "橙", "灰"]),
            person: f"E{rng.randrange(1, 15):03}",
            val: "" if i % 13 == 0 else rng.randrange(-49, 188),
        }
        for i in range(53 + k)
    ]
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=heads, lineterminator="\n")
    w.writeheader()
    w.writerows(table)
    queries = []

    def add(q, rows, group, f):
        d = defaultdict(list)
        for row in rows:
            d[row[group] if group else "全部"].append(row)
        queries.append((q, {key: (f(rr), len(rr)) for key, rr in d.items()}, (f(rows), len(rows))))

    def values(rs):
        return [r[val] for r in rs if r[val] != ""]

    add("按" + cat + "平均" + val, table, cat, lambda rs: statistics.mean(values(rs)))
    add("按日" + val + "合计", table, day, lambda rs: sum(values(rs)))
    add("按" + cat + person + "去重计数", table, cat, lambda rs: len({r[person] for r in rs}))
    add(
        "只看青，" + val + "中位数",
        [r for r in table if r[cat] == "青"],
        None,
        lambda rs: statistics.median(values(rs)),
    )
    add("按" + cat + val + "缺失数", table, cat, lambda rs: sum(r[val] == "" for r in rs))
    add(
        val + ">=40，按" + cat + "记录数",
        [r for r in table if r[val] != "" and r[val] >= 40],
        cat,
        len,
    )
    return code, out.getvalue(), queries


def test_twenty_unseen_schemas(p, upload):
    rng = random.Random(532087)
    questions, groups = 0, 0
    for k in range(20):
        code, csv_text, checks = formulas(rng, k)
        name = "对象" + code
        key = upload(p, name + ".csv", csv_text)
        tid = p.new_task()
        for query, expected, total in checks:
            _, r = service.respond(p, tid, f"@{name} {query}")
            assert r["kind"] == "analysis", (query, r)
            assert r["total"]["v"] == pytest.approx(total[0], abs=1e-9)
            assert r["total"]["n"] == total[1]
            assert len(r["values"]) == len(expected)
            assert r["used"] == [key]
            space = p.space([key], r)
            for item in r["values"]:
                val, count = expected[item["label"]]
                assert item["v"] == pytest.approx(val, abs=1e-9)
                assert item["n"] == count
                _, rows, _ = compute.evidence(
                    space, intent.validate(r["plan"]), item["label"], True
                )
                assert len(rows) == count
                groups += 1
            questions += 1
    assert (questions, groups) == (120, 480)


def test_task_context_is_local(p, upload):
    f = upload(p, "故障记录.csv", "单号,机房,修复分钟\nT1,北区,10\nT2,北区,20\nT3,南区,41")
    l = upload(
        p,
        "登录记录.csv",
        "会话号,终端,用户编号\nS1,手机,U1\nS2,手机,U1\nS3,网页,U2\nS4,网页,U1\nS5,网页,U3\nS6,手机,U4",
    )
    task = p.new_task()
    other = p.new_task()
    raw, r = service.respond(p, task, "@故障记录 只看北区，平均修复分钟")
    assert r["used"] == [f] and r["total"]["v"] == 15
    service.append(p, task, raw, r)
    assert service.respond(p, other, "改成合计")[1]["kind"] == "clarify"
    r2 = service.respond(p, other, "@登录记录 按终端用户编号去重计数")[1]
    assert r2["used"] == [l] and r2["total"]["v"] == 4
    assert {x["label"]: x["v"] for x in r2["values"]} == {"手机": 2, "网页": 3}
    assert service.respond(p, task, "改成合计")[1]["total"]["v"] == 30


def test_daily_and_explicit_override(p, upload):
    greenhouse = upload(
        p,
        "温室观测.csv",
        "观测日期,分区,用电量\n2026-12-01,东棚,3\n2026-12-01,西棚,5\n2026-12-02,东棚,11",
    )
    stores = upload(
        p,
        "门店用电.csv",
        "抄表日期,地区,用电量\n2026-07-10,华东,30\n2026-07-10,华南,50\n2026-07-11,华东,45",
    )
    tid = p.new_task()
    raw, r = service.respond(p, tid, "@温室观测 按日用电量合计")
    assert r["used"] == [greenhouse] and r["temporal"]
    assert [x["v"] for x in r["values"]] == [8, 11]
    assert r["total"]["v"] == 19
    service.append(p, tid, raw, r)
    r = service.respond(p, tid, "@门店用电 只看华东，用电量合计")[1]
    assert r["total"]["v"] == 75 and r["used"] == [stores]


def test_do_not_guess_ambiguous_requests(p, upload):
    key = upload(p, "观测.csv", "地区,光照,温度\n东区,13,20\n西区,25,39")
    tid = p.new_task()
    for q in [
        "合计",
        "平均风力",
        "只看北区，温度平均",
        "按班组温度合计",
        "删除文件",
        "温度和光照合计",
    ]:
        r = service.respond(p, tid, "@观测 " + q)[1]
        assert r["kind"] in ("clarify", "empty"), (q, r)
    with pytest.raises(Problem):
        service.respond(p, tid, "@观测 按地区温度合计", versions={key: 2})


def test_time_grains_null_groups_and_zeroes(p, upload):
    key = upload(
        p,
        "时序.csv",
        "站点,日期,温度,备注\nU1,2025-12-31,-12.5,\nU2,2026-01-01,0,\nU1,2026-02-03,,\nU1,2026-04-09,2.5,\nU4,2026-04-30,0,\n,2026-05-01,25,",
    )
    tid = p.new_task()

    def ask(q):
        r = service.respond(p, tid, "@时序 " + q)[1]
        assert r["kind"] == "analysis", r
        return {v["label"]: v["v"] for v in r["values"]}

    assert ask("按月平均温度") == {
        "2025-12": -12.5,
        "2026-01": 0,
        "2026-02": None,
        "2026-04": 1.25,
        "2026-05": 25,
    }
    assert ask("按季度温度合计") == {"2025-Q4": -12.5, "2026-Q1": 0, "2026-Q2": 27.5}
    assert ask("按年温度最大值") == {"2025": -12.5, "2026": 25}
    assert ask("日期>=2026-01-01，按年温度最小值") == {"2026": 0}
    assert ask("温度为空，记录数") == {"全部": 1}
    assert ask("各站点有多少条记录？") == {"U1": 3, "U2": 1, "U4": 1, None: 1}
    assert ask("按站点温度中位数") == {"U1": -5, "U2": 0, "U4": 0, None: 25}
    assert ask("温度重复数") == {"全部": 1}
    assert ask("按站点温度去重计数") == {"U1": 2, "U2": 1, "U4": 1, None: 1}
    assert "整列为空" in service.respond(p, tid, "@时序 备注合计")[1]["summary"]
    _, rows, original = compute.evidence(
        p.space([key]), intent.Plan(group="站点", op="count"), None, True
    )
    assert len(rows) == 1 and original(rows[0])[-2] == "25"


def test_ascii_column_names_inside_other_words_and_followup(p, upload):
    upload(p, "events.csv", "id,t,sensor,signal\n01,A,F1,0\n02,A,F2,2\n03,B,F1,4")
    tid = p.new_task()

    def ask(q, n):
        raw, r = service.respond(p, tid, q)
        assert r["kind"] == "analysis" and r["total"]["v"] == n, r
        service.append(p, tid, raw, r)
        return {v["label"]: v["v"] for v in r["values"]}

    assert ask("@events COUNT distinct ID by sensor", 3) == {"F1": 2, "F2": 1}
    assert ask("@events avg signal by SENSOR", 2) == {"F1": 2, "F2": 2}
    assert ask("total signal by t", 6) == {"A": 2, "B": 4}
    assert ask("@events sum signal where T=B", 4) == {"全部": 4}
    assert ask("@events 按t统计总signal", 6) == {"A": 2, "B": 4}
    assert ask("@events count by sensor", 3) == {"F1": 2, "F2": 1}
    assert service.respond(p, tid, "@events sum signal by time")[1]["kind"] == "clarify"


def test_multiple_profile_batches_are_not_sampled(p, upload):
    upload(
        p,
        "批次.csv",
        "id,通道,测值\n" + "".join(f"{i},G{i % 8},{i % 6 - 3}\n" for i in range(21000)),
    )
    answer = service.respond(p, p.new_task(), "@批次 按通道测值合计")[1]
    assert answer["total"] == {"n": 21000, "valid": 21000, "v": -10500}
    assert answer["proof"]["verified"] and len(answer["values"]) == 8
    for item in answer["values"]:
        assert item["n"] == 2625 and item["v"] == sum(
            j % 6 - 3 for j in range(int(item["label"][1:]), 21000, 8)
        )


def test_email_filter_is_data_not_a_mention(p, upload):
    upload(p, "联系人.csv", "邮箱,次数\na@example.org,4\nb@example.org,3")
    _, answer = service.respond(p, p.new_task(), "@联系人 邮箱=a@example.org，记录数")
    assert answer["total"]["v"] == 1
    assert answer["plan"]["filters"][0]["value"] == "a@example.org"
