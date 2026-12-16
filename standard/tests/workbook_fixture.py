"""A real compressed workbook with a long text column, no padding or external data."""

from random import Random

from openpyxl import Workbook


def write_large_book(path):
    rng = Random(213)
    book = Workbook(write_only=True)
    sheet = book.create_sheet("订单")
    sheet.append(["区域", "金额", "说明", "序号", "代码", *[f"维度{j}" for j in range(6)]])
    for i in range(1, 12001):
        sheet.append(
            [
                "华南" if i % 2 else "华东",
                1 if i < 12000 else 7,
                rng.randbytes(780).hex() + "备注" * 160,
                i,
                "001" if i == 12000 else "1",
                *range(6),
            ]
        )
    book.save(path)
    assert path.stat().st_size > 8 * 1024**2
    return path
