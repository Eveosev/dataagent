"""Local readers for Office containers and PDF text. No archive member is extracted to disk."""

import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

from defusedxml import ElementTree

from .common import stop

MAX_TEXT = 8 * 1024**2
MAX_LINES = 50_000
MAX_PAGES = 400


def check_office(archive):
    entries = archive.infolist()
    if len(entries) > 2500 or sum(i.file_size for i in entries) > 80 * 1024**2:
        stop("压缩文件展开后过大，请拆分文件。", 413)
    if any(i.flag_bits & 1 for i in entries):
        stop("文件已加密，请先解密。", 403)
    if any(i.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED) for i in entries):
        stop("无法读取压缩文件，请先解压并选取其中的资料。")
    if len({i.filename for i in entries}) != len(entries):
        stop("压缩包包含同名条目，无法确定要读取的内容。", 403)


def word(archive):
    # Visit only body paragraphs, including text inside table cells. Do not follow
    # relationships or collect headers, comments, embedded files or deleted runs.
    lines, anchors = [], []
    paragraph = chars = 0
    with archive.open("word/document.xml") as file:
        for _, el in ElementTree.iterparse(file, forbid_dtd=True):
            if not el.tag.endswith("}p"):
                continue
            paragraph += 1
            parts = []
            for node in el.iter():
                tag = node.tag.rsplit("}", 1)[-1]
                if tag == "t" and node.text:
                    parts.append(node.text)
                elif tag == "tab":
                    parts.append("\t")
                elif tag in {"br", "cr"}:
                    parts.append("\n")
            for line in "".join(parts).splitlines():
                if line.strip():
                    chars += len(line)
                    if chars > MAX_TEXT or len(lines) >= MAX_LINES:
                        stop("Word 正文过长，请拆分文档。", 413)
                    lines.append(line)
                    anchors.append(f"段落 {paragraph}")
            el.clear()
    if not lines:
        stop("Word 正文中没有可读取的文字，请检查文档或先对图片做文字识别。")
    return lines, anchors, ["已提取正文和表格中的文字，不含图片、页眉、页脚和批注。"]


def _pdf_worker(password):
    from pdfminer.converter import TextConverter
    from pdfminer.layout import LAParams
    from pdfminer.pdfdocument import (
        PDFEncryptionError,
        PDFPasswordIncorrect,
        PDFTextExtractionNotAllowed,
    )
    from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
    from pdfminer.pdfpage import PDFPage

    lines, anchors, empty = [], [], []
    chars = 0
    try:
        stream = io.BytesIO(sys.stdin.buffer.read())
        fonts = PDFResourceManager(caching=False)
        pages = PDFPage.get_pages(stream, password=password, caching=False, check_extractable=True)
        for n, page in enumerate(pages, 1):
            if n > MAX_PAGES:
                sys.exit(3)
            with io.StringIO() as output:
                device = TextConverter(fonts, output, laparams=LAParams())
                PDFPageInterpreter(fonts, device).process_page(page)
                text = output.getvalue()
            if not text.strip():
                empty.append(n)
            chars += len(text)
            if chars > MAX_TEXT:
                sys.exit(3)
            for index, line in enumerate(text.splitlines(), 1):
                if line.strip():
                    if len(lines) >= MAX_LINES:
                        sys.exit(3)
                    lines.append(line)
                    anchors.append(f"第 {n} 页 · {index}")
    except (PDFPasswordIncorrect, UnicodeEncodeError):
        # Older PDF security handlers only accept Latin-1 passwords.
        sys.exit(2)
    except PDFTextExtractionNotAllowed:
        sys.exit(4)
    except PDFEncryptionError:
        sys.exit(5)
    warnings = []
    if empty:
        pages = "、".join(map(str, empty[:10]))
        warnings.append(f"第 {pages} 页等共 {len(empty)} 页没有可提取文字，未纳入分析。")
    sys.stdout.buffer.write(json.dumps([lines, anchors, warnings], ensure_ascii=False).encode())


def _office_worker(password):
    from msoffcrypto.exceptions import InvalidKeyError
    from msoffcrypto.format.ooxml import OOXMLFile

    # Only OOXML encrypted packages. Do not treat other OLE containers as such.
    document = OOXMLFile(io.BytesIO(sys.stdin.buffer.read()))
    if not document.is_encrypted() or not document.file.exists("EncryptedPackage"):
        sys.exit(5)
    if not password:
        sys.exit(2)
    try:
        document.load_key(password=password, verify_password=True)
    except InvalidKeyError:
        sys.exit(2)
    # Buffer until integrity checks have completed. Never write a decrypted file.
    out = io.BytesIO()
    document.decrypt(out, verify_integrity=True)
    sys.stdout.buffer.write(out.getbuffer())


def _xls_rows(sheet, datemode, remaining):
    import xlrd

    rows, anchors, bad = [], [], set()
    for n, row in enumerate(sheet.get_rows(), 1):
        if not any(c.ctype != xlrd.XL_CELL_EMPTY for c in row):
            continue
        values = [""] * sheet.ncols
        for j, c in enumerate(row):
            v = c.value
            if c.ctype == xlrd.XL_CELL_DATE:
                stamp = xlrd.xldate_as_datetime(v, datemode)
                if 0 <= v < 1:
                    stamp = stamp.time()
                elif v.is_integer():
                    stamp = stamp.date()
                v = stamp.isoformat()
            elif c.ctype == xlrd.XL_CELL_BOOLEAN:
                v = bool(v)
            elif c.ctype == xlrd.XL_CELL_ERROR or (c.ctype == xlrd.XL_CELL_TEXT and v == ""):
                # BIFF encodes an uncached formula as an explicit empty string.
                # Blank cells are XL_CELL_EMPTY and don't taint other values.
                bad.add(j)
                v = ""
            if isinstance(v, str):
                remaining -= len(v)
                if remaining < 0:
                    sys.exit(3)
            values[j] = v
        rows.append(values)
        anchors.append(f"{sheet.name} · {n}")
    return remaining, (sheet.name, sheet.ncols, rows, anchors, sorted(bad))


def _xls_worker():
    import xlrd

    from .sources import MAX_CELLS, MAX_COLS, MAX_ROWS, MAX_SHEETS

    try:
        book = xlrd.open_workbook(
            file_contents=sys.stdin.buffer.read(),
            logfile=io.StringIO(),
            on_demand=True,
            ragged_rows=True,
        )
    except xlrd.XLRDError as exc:
        if "encrypted" in str(exc).lower():
            sys.exit(5)
        raise
    total, remaining = 0, 8 * MAX_TEXT
    sheets = []
    with book:
        if book.nsheets > MAX_SHEETS:
            sys.exit(3)
        for i in range(book.nsheets):
            sheet = book.sheet_by_index(i)
            if not sheet.visibility:
                total += sheet.nrows * sheet.ncols
                if (
                    sheet.nrows > MAX_ROWS + 1
                    or sheet.ncols > MAX_COLS
                    or total > 3 * MAX_CELLS
                    or max(0, sheet.nrows - 1) * sheet.ncols > MAX_CELLS
                ):
                    sys.exit(3)
                remaining, values = _xls_rows(sheet, book.datemode, remaining)
                sheets.append(values)
            if book.on_demand:
                book.unload_sheet(i)
    sys.stdout.buffer.write(json.dumps(sheets, ensure_ascii=False, allow_nan=False).encode())


def _document_worker():
    import logging

    logging.disable(logging.CRITICAL)
    kind, password = json.loads(sys.stdin.buffer.readline())
    if kind == "PDF":
        _pdf_worker(password)
    elif kind == "XLS":
        _xls_worker()
    else:
        _office_worker(password)


def _read_document(kind, data, password):
    # Document readers run in a short-lived interpreter with the bundled site packages.
    # Pass the password only via stdin, never argv, environment, logs, or a file.
    import pdfminer

    code = (
        "import sys;sys.path[:0]=sys.argv[1:];"
        "from workbench.server.readers import _document_worker;_document_worker()"
    )
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-IB",
                "-c",
                code,
                str(Path(__file__).resolve().parents[2]),
                str(Path(pdfminer.__file__).resolve().parents[1]),
            ],
            check=False,
            input=json.dumps([kind, password]).encode() + b"\n" + data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={},
            timeout=18,
        )
    except subprocess.TimeoutExpired:
        stop(f"{kind} 读取超时，请拆分后重试。", 413)
    if kind == "XLS" and result.returncode:
        if result.returncode == 3:
            stop("旧版 Excel 行列数、工作表数量或内容过多，请拆分后重试。", 413)
        if result.returncode == 5:
            stop("旧版 Excel 使用了打开密码，请先解锁并另存为 .xlsx 后再导入。", 403)
        stop("无法识别旧版 Office 文件结构，请核对文件是否完整。")
    if result.returncode == 2:
        message = "密码不正确，请重试。" if password else "文件已加密，请输入打开密码。"
        stop(message, 403, passwordRequired=True)
    if result.returncode == 3:
        stop(f"PDF 超过 {MAX_PAGES} 页或文字量过大，请分段提交。", 413)
    if result.returncode == 4:
        stop("此 PDF 禁止提取文字，请获取允许提取的副本。", 403)
    if result.returncode == 5 or (kind == "Office" and result.returncode):
        stop(f"无法打开加密的 {kind} 文件，请检查原件或提供可读取的副本。", 403)
    if result.returncode:
        stop("无法解析 PDF 的页面结构，请检查文件是否完整。")
    return result.stdout


def unlock_office(data, password):
    return _read_document("Office", data, password)


def pdf(data, password=""):
    lines, anchors, warnings = json.loads(_read_document("PDF", data, password))
    if not lines or not any(line.strip() for line in lines):
        stop("PDF 没有可提取的文字层。若为扫描件，请先识别文字。")
    return lines, anchors, warnings


def xls(data):
    return json.loads(_read_document("XLS", data, ""))
