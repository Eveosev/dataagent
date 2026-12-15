"""Rebuild the entirely synthetic, deterministic example for the local workspace."""

import csv
from calendar import monthrange
from pathlib import Path
from random import Random


def generate(output):
    rng = Random(1215)
    regions = {
        "华东": (32500, 1.22),
        "华南": (27800, 1.18),
        "华北": (26200, 0.94),
        "西南": (17700, 1.32),
        "华中": (14500, 1.13),
        "西北": (9300, 1.08),
    }
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["订单号", "日期", "区域", "渠道", "产品", "状态", "支付金额", "退款金额"])
    n = 0
    for i in range(12):
        year, month = (2025, 10 + i) if i < 3 else (2026, i - 2)
        for region, (base, growth) in regions.items():
            for day in [1, 5, 10, 14, 19, 22, 26, monthrange(year, month)[1]]:
                for channel, rate in [("直营", 1.15), ("经销", 0.86), ("线上", 0.72)]:
                    n += 1
                    paid = rng.random() > 0.074
                    amount = round(
                        base
                        * rate
                        * rng.uniform(0.70, 1.30)
                        * (growth if i >= 9 else (0.77 + i * 0.03))
                    )
                    refund = (
                        rng.choice([0, 0, 0, 0, round(amount * rng.uniform(0.1, 0.5))])
                        if paid
                        else 0
                    )
                    writer.writerow(
                        [
                            f"SO-{n:05}",
                            f"{year}-{month:02}-{day:02}",
                            region,
                            channel,
                            rng.choice(["专业版", "基础版", "企业版"]),
                            "已支付" if paid else "已取消",
                            amount if paid else 0,
                            refund,
                        ]
                    )


if __name__ == "__main__":
    with (Path(__file__).resolve().parents[1] / "samples" / "orders.csv").open(
        "w", newline=""
    ) as f:
        generate(f)
