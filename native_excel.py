"""Read real BECH hourly exports. No Excel automation or formula evaluation in this reader."""

from __future__ import annotations

import calendar
import csv
import datetime as dt
import math
from pathlib import Path
import re
import uuid
import zipfile

import bridge as b
import handoff as h

HEADERS = (
    "日期",
    "时刻",
    "热负荷(kW)",
    "热回收(热负荷)(kW)",
    "冷负荷(kW)",
    "热回收(冷负荷)(kW)",
    "潜热冷负荷(kW)",
    "耗热量(kWh)",
    "耗冷量(kWh)",
)
MAX_SIZE = 250_000_000


def office_zip(path):
    """Check the directory before inflation. Reject macro entries and external workbook parts."""
    with zipfile.ZipFile(path) as z:
        entries = z.infolist()
        if len(entries) > 10000 or sum(i.file_size for i in entries) > MAX_SIZE:
            raise ValueError("Office 文件解压体积或条目过多")
        names = {i.filename.lower() for i in entries}
        if len(names) != len(entries) or "[content_types].xml" not in names:
            raise ValueError("Office 内容类型缺失或存在重名文件")
        if any(
            x.endswith("vbaproject.bin")
            or x.startswith(("xl/macrosheets/", "xl/externallinks/"))
            or x.startswith("/")
            or ".." in x.split("/")
            for x in names
        ):
            raise ValueError("不接受含宏、外链工作簿或异常路径的 Office 文稿")
        if b"macroenabled" in z.read("[Content_Types].xml").lower() or z.testzip():
            raise ValueError("文稿为宏格式或已损坏")
        return {"entries": len(entries)}


def check_ole(path):
    import olefile

    with olefile.OleFileIO(str(path)) as ole:
        streams = ole.listdir(streams=True, storages=True)
        if any(
            x.casefold() in {"vba", "_vba_project_cur", "macros", "encryptedpackage"}
            for item in streams
            for x in item
        ):
            raise ValueError("不接受含 VBA 或加密的 OLE 文件")
        tables = {"workbook", "book"} if path.suffix.lower() == ".xls" else {"worddocument"}
        if not any(len(s) == 1 and s[0].lower() in tables for s in streams):
            raise ValueError("未找到相应的 Office 文稿数据流")
    return {"ole_container": True}


def canonical(value):
    return re.sub(r"\s+", "", str(value)).replace("（", "(").replace("）", ")").lower()


def headers_match(values):
    return tuple(map(canonical, values[:9])) == tuple(map(canonical, HEADERS))


def number(x):
    if type(x) not in (float, int) or not math.isfinite(x):
        raise ValueError("结果区存在缺失值、公式或非数值")
    return float(x)


def timestamp(day, hour, epoch):
    if isinstance(day, dt.datetime):
        if day.time() != dt.time():
            raise ValueError("日期列含非零时间")
        day = day.date()
    if not isinstance(day, dt.date):
        serial = number(day)
        if not serial.is_integer() or not 0 <= serial <= 2958465:
            raise ValueError("日期序号无效")
        day = epoch.date() + dt.timedelta(days=int(serial))
    if isinstance(hour, dt.time):
        if hour.minute or hour.second or hour.microsecond:
            raise ValueError("需要逐整点输出")
        hour = hour.hour
    else:
        v = number(hour) * 24
        if not 0 <= v < 24 or abs(v - round(v)) > 1e-6:
            raise ValueError("时刻列应为 Excel 整点时间")
        hour = round(v)
    return dt.datetime.combine(day, dt.time(hour))


def parse_rows(rows, epoch):
    values = []
    start = None
    header = None
    for index, row in enumerate(rows, 1):
        if not header:
            if headers_match(row):
                header = index
            elif index >= 12:
                break
            continue
        if all(x in (None, "") for x in row):
            continue
        if len(row) < 9:
            raise ValueError("缺少逐时负荷数据列")
        when = timestamp(row[0], row[1], epoch)
        if start is None:
            start = dt.datetime(when.year, 1, 1)
        if when != start + dt.timedelta(hours=len(values)):
            raise ValueError(f"第 {index} 行日期或时刻不连续")
        values.append((when, *map(number, row[2:9])))
    if not header:
        return None
    if not values or len(values) != (8784 if calendar.isleap(start.year) else 8760):
        raise ValueError(f"全年逐时数据未写完或缺行，当前 {len(values)} 个时刻")
    if not any(row[1] or row[3] for row in values):
        raise ValueError("全年冷热负荷均为零，请复核计算模型")
    return values


def load(path):
    path = Path(path)
    if not 0 < path.stat().st_size <= MAX_SIZE:
        raise ValueError("工作簿为空或过大")
    matches = []
    if path.suffix.lower() == ".xlsx":
        import openpyxl

        office_zip(path)
        book = openpyxl.load_workbook(path, read_only=True, data_only=False, keep_links=False)
        try:
            if len(book.worksheets) > 64:
                raise ValueError("工作表过多")
            for sheet in book.worksheets:
                if sheet.sheet_state != "visible":
                    continue
                if (sheet.max_row or 0) > 10000:
                    raise ValueError("工作表超出已适配的逐时布局")
                rows = sheet.iter_rows(max_col=9, max_row=10001, values_only=True)
                try:
                    parsed = parse_rows(rows, book.epoch)
                finally:
                    rows.close()
                if parsed:
                    matches.append((sheet.title, parsed))
        finally:
            book.close()
    elif path.suffix.lower() == ".xls":
        import xlrd

        check_ole(path)
        book = xlrd.open_workbook(str(path), on_demand=True)
        try:
            if book.nsheets > 64:
                raise ValueError("工作表过多")
            epoch = dt.datetime(1904, 1, 1) if book.datemode else dt.datetime(1899, 12, 30)
            for sheet in book.sheets():
                if sheet.visibility:
                    continue
                if sheet.nrows > 10000:
                    raise ValueError("工作表超出已适配的逐时布局")

                def rows():
                    for i in range(sheet.nrows):
                        yield tuple(
                            cell.value
                            if cell.ctype not in (xlrd.XL_CELL_ERROR, xlrd.XL_CELL_BOOLEAN)
                            else None
                            for cell in sheet.row(i)[:9]
                        )

                parsed = parse_rows(rows(), epoch)
                if parsed:
                    matches.append((sheet.name, parsed))
        finally:
            book.release_resources()
    else:
        raise ValueError("请选择 XLS 或 XLSX")
    if len(matches) != 1:
        raise ValueError("需要唯一的建筑整体逐时负荷表，空模板或其他布局不可验收")
    return matches[0]


def statistics(sheet, rows):
    def stats(part):
        heat = max(part, key=lambda r: r[1])
        cool = max(part, key=lambda r: r[3])
        return dict(
            hours=len(part),
            heat_peak_kw=heat[1],
            cool_peak_kw=cool[3],
            heat_peak_at=heat[0].isoformat(),
            cool_peak_at=cool[0].isoformat(),
            heat_kwh=round(math.fsum(r[6] for r in part), 6),
            cool_kwh=round(math.fsum(r[7] for r in part), 6),
        )

    months = [dict(month=i, **stats([r for r in rows if r[0].month == i])) for i in range(1, 13)]
    return dict(
        sheet=sheet,
        year=rows[0][0].year,
        marker="全年逐时负荷",
        annual=stats(rows),
        monthly=months,
        hourly_verified=True,
    )


def verify(path):
    return statistics(*load(path))


def source(drawing, filename, report_run):
    path = h.case_path("BECH", drawing)
    if bool(filename) == bool(report_run):
        raise ValueError("指定案例内文件名或 native_report 任务号，两者选一")
    if report_run:
        import native_report

        r = native_report.read(report_run)
        if (
            r["module"] != "BECH"
            or not r.get("export_verified")
            or Path(r["drawing"]) != path
            or h.digest(path) != r["drawing_sha256"]
        ):
            raise ValueError("报告记录与图纸不一致")
        src = Path(r["report"]["path"])
        if (
            src.parent != native_report.n.ROOT / report_run
            or src.resolve() != src
            or src.suffix.lower() not in (".xls", ".xlsx")
            or h.digest(src) != r["report"]["sha256"]
        ):
            raise ValueError("原生报告文件或摘要不匹配")
    else:
        if (
            Path(filename).name != filename
            or ":" in filename
            or filename.startswith("~")
            or Path(filename).suffix.lower() not in (".xls", ".xlsx")
        ):
            raise ValueError("仅接受同目录的 Excel 文件名")
        src = path.parent / filename
        if src.resolve() != src or not src.is_file():
            raise ValueError("文件不在副本目录")
    return src


def annual(drawing, filename="", report_run="", export_csv=False, export_board=False):
    src = source(drawing, filename, report_run)
    before = h.digest(src)
    sheet, rows = load(src)
    result = statistics(sheet, rows)
    if h.digest(src) != before:
        raise ValueError("读取时工作簿发生变化")
    result.update(
        module="BECH",
        source=str(src),
        sha256=before,
        report_run=report_run,
        simulation_verified=False,
        native_verified=False,
        state="hourly_checked",
        note="仅复核逐时时序与数值。热回收列未重复扣减。工况、负荷口径和合规性需复核。",
    )
    if export_csv or export_board:
        dest = b.BASE / "exports" / uuid.uuid4().hex
        if dest.resolve() != dest:
            raise ValueError("导出目录异常")
        dest.mkdir(parents=True)
    if export_csv:
        with (dest / "hourly.csv").open("x", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(HEADERS)
            for when, *values in rows:
                w.writerow([when.date().isoformat(), when.time().isoformat(), *values])
        with (dest / "monthly.csv").open("x", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, list(result["monthly"][0]))
            w.writeheader()
            w.writerows(result["monthly"])
        result["exports"] = [dict(file=str(p), sha256=h.digest(p)) for p in sorted(dest.glob("*.csv"))]
    if export_board:
        from load_board import render

        outputs = render(dest, result, rows)
        result["board"] = [dict(file=str(p), sha256=h.digest(p)) for p in outputs]
        if len(outputs) == 1:
            result["warning"] = "未检测到微软雅黑字体，仅输出矢量 SVG。"
    if export_board or export_csv:
        result["summary"] = str(dest / "summary.json")
        result["export_id"] = dest.name
        b.save(dest / "summary.json", result)
    return result
