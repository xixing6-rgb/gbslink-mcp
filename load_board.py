"""Data-only BECH competition sheet. One layout for SVG and high-resolution PNG."""

from __future__ import annotations

import calendar
import datetime as dt
from html import escape
import math
import os
from pathlib import Path

WIDTH, HEIGHT = 1740, 1234
BG, INK, MUTED, RULE = "#fcfbf7", "#173437", "#506b6a", "#cfdbd7"
HEAT, COOL = "#c45326", "#006e86"
ORANGE = ["#f1f0eb", "#f9e5d4", "#facfb1", "#f8b687", "#ee955a", "#e47736", "#ca5325", "#ac381e", "#852717"]
BLUE = ["#f1f0eb", "#dbeef0", "#bbdde2", "#91cbd2", "#61b3c0", "#308fa4", "#137388", "#01516b", "#123d52"]


class Sheet:
    def __init__(self, title="全年冷热负荷 · 月度耗热耗冷量、峰值日和逐时分布"):
        self.items = [
            '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
            'font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif">' % (WIDTH, HEIGHT, WIDTH, HEIGHT),
            f"<title>{escape(title)}</title>",
        ]
        self.image = None
        self.cache = {}
        self.font = Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "Fonts"
        if all((self.font / f).is_file() for f in ("msyh.ttc", "msyhbd.ttc")):
            from PIL import Image, ImageDraw

            self.image = Image.new("RGB", (WIDTH * 2, HEIGHT * 2), BG)
            self.canvas = ImageDraw.Draw(self.image)
        self.rect(0, 0, WIDTH, HEIGHT, BG)

    def rect(self, x, y, w, h, color, tip=""):
        if w <= 0 or h <= 0:
            return
        title = "<title>" + escape(tip) + "</title>" if tip else ""
        self.items.append(
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{color}">{title}</rect>'
        )
        if self.image:
            self.canvas.rectangle(
                (
                    round(x * 2),
                    round(y * 2),
                    max(round(x * 2), round((x + w) * 2) - 1),
                    max(round(y * 2), round((y + h) * 2) - 1),
                ),
                fill=color,
            )

    def text(self, x, y, s, size=18, color=INK, bold=False, align="start"):
        weight = 700 if bold else 400
        self.items.append(
            f'<text x="{x:.2f}" y="{y:.2f}" fill="{color}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="{align}">{escape(str(s))}</text>'
        )
        if self.image:
            from PIL import ImageFont

            key = (size, bold)
            if key not in self.cache:
                name = "msyhbd.ttc" if bold else "msyh.ttc"
                self.cache[key] = ImageFont.truetype(str(self.font / name), size * 2)
            anchor = dict(start="ls", middle="ms", end="rs")[align]
            self.canvas.text((x * 2, y * 2), str(s), fill=color, font=self.cache[key], anchor=anchor)

    def line(self, points, color=RULE, width=1):
        pairs = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
        self.items.append(
            f'<polyline points="{pairs}" stroke="{color}" stroke-width="{width}" '
            'stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        )
        if self.image:
            self.canvas.line(
                [(x * 2, y * 2) for x, y in points], fill=color, width=int(width * 2), joint="curve"
            )

    def dot(self, x, y, color):
        self.items.append(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="6" fill="{color}" stroke="{BG}" stroke-width="2"/>'
        )
        if self.image:
            self.canvas.ellipse(
                (x * 2 - 12, y * 2 - 12, x * 2 + 12, y * 2 + 12), fill=color, outline=BG, width=4
            )

    def save(self, folder, stem="annual"):
        target = folder / (stem + ".svg")
        with target.open("x", encoding="utf-8") as f:
            f.write("\n".join([*self.items, "</svg>"]))
        outputs = [target]
        if self.image:
            png = folder / (stem + ".png")
            with png.open("xb") as f:
                self.image.save(f, "PNG", dpi=(300, 300))
            self.image.close()
            outputs.append(png)
        return outputs


def scale(value):
    if not value:
        return 1
    decade = 10 ** math.floor(math.log10(value))
    return min(k * decade for k in (1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10) if k * decade >= value)


def number(value):
    if value and abs(value) < 0.01:
        return f"{value:.3g}"
    return f"{value:,.2f}"


def render(folder, result, rows):
    if any(r[j] < 0 for r in rows for j in (1, 3, 6, 7)):
        raise ValueError("存在负值，请核对冷热负荷和耗量符号，未绘制单向坐标图")
    year = result["year"]
    annual = result["annual"]
    months = result["monthly"]
    days = len(rows) // 24
    sheet = Sheet()
    t = sheet.text
    sheet.rect(58, 37, 8, 22, COOL)
    sheet.rect(70, 37, 8, 22, HEAT)
    t(95, 56, "GBSLink     /     BECH     +     逐时负荷分析", 18, MUTED, True)
    t(
        1680,
        56,
        f"工作簿年份  {year}     /     {annual['hours']:,} 个整点     /     建筑整体",
        18,
        MUTED,
        False,
        "end",
    )
    t(58, 132, "全年冷热负荷", 54, INK, True)
    origin = "斯维尔暖通负荷原生导出" if result.get("report_run") else "用户提供的逐时工作簿"
    t(1680, 126, origin + "     ·     GBSLink 数据整理与制图", 21, MUTED, False, "end")
    sheet.line([(58, 160), (1680, 160)], INK, 2)
    for i, (label, key, unit, color) in enumerate(
        [
            ("峰值热负荷", "heat_peak_kw", "kW", HEAT),
            ("峰值冷负荷", "cool_peak_kw", "kW", COOL),
            ("全年耗热量", "heat_kwh", "MWh", HEAT),
            ("全年耗冷量", "cool_kwh", "MWh", COOL),
        ]
    ):
        x = 62 + i * 414
        if i:
            sheet.line([(x - 24, 184), (x - 24, 290)])
        t(x, 207, label + "   /   " + unit, 19, MUTED, True)
        t(x, 258, number(annual[key] / (1000 if i >= 2 else 1)), 43, color, True)
        if i < 2:
            when = dt.datetime.fromisoformat(annual[("heat" if i == 0 else "cool") + "_peak_at"])
            subtitle = when.strftime("%m 月 %d 日    %H:%M")
        else:
            m = max(months, key=lambda v: v[key])
            subtitle = (
                f"最高月    {m['month']:02d} 月    {number(m[key] / 1000)} MWh" if m[key] else "全年为零"
            )
        t(x, 290, subtitle, 17, MUTED)
    sheet.line([(58, 318), (1680, 318)])
    t(58, 362, "01   每月耗热量与耗冷量", 26, INK, True)
    t(992, 362, "02   峰值日的逐时负荷", 26, INK, True)
    for x, color, name in [(63, HEAT, "耗热量"), (192, COOL, "耗冷量")]:
        sheet.rect(x, 385, 17, 13, color)
        t(x + 25, 398, name, 17, MUTED)
    max_kwh = scale(max(max(m["heat_kwh"], m["cool_kwh"]) for m in months) / 1000)
    max_kw = scale(max(annual["heat_peak_kw"], annual["cool_peak_kw"]))
    top, base = 433, 627
    for left, right, maximum, unit in [(124, 930, max_kwh, "MWh"), (1055, 1679, max_kw, "kW")]:
        t(right, 399, unit, 16, MUTED, False, "end")
        for j in range(5):
            y = base - j * (base - top) / 4
            sheet.line([(left, y), (right, y)], RULE)
            t(left - 13, y + 6, f"{j * maximum / 4:.4g}", 15, MUTED, False, "end")
    for i, month in enumerate(months):
        x = 124 + (i + 0.5) * (930 - 124) / 12
        t(x, 655, f"{i + 1:02d}", 16, MUTED, False, "middle")
        for j, (key, color, caption) in enumerate([("heat_kwh", HEAT, "热"), ("cool_kwh", COOL, "冷")]):
            v = month[key] / 1000
            h = v * (base - top) / max_kwh
            sheet.rect(x - 20 + j * 22, base - h, 18, h, color, f"{i + 1} 月耗{caption}量 {number(v)} MWh")
            if v and month[key] == max(m[key] for m in months):
                t(x - 11 + j * 22, base - h - 9, f"{v:.3g}", 15, color, True, "middle")
    for j, (series, index, color) in enumerate([("heat", 1, HEAT), ("cool", 3, COOL)]):
        peak = dt.datetime.fromisoformat(annual[series + "_peak_at"])
        day = [r for r in rows if r[0].date() == peak.date()]
        points = [(1055 + r[0].hour * 624 / 23, base - r[index] / max_kw * (base - top)) for r in day]
        sheet.line(points, color, 3)
        if annual[series + "_peak_kw"]:
            sheet.dot(*points[peak.hour], color)
        x = 996 + 235 * j
        sheet.line([(x, 392), (x + 21, 392)], color, 3)
        t(x + 31, 398, ("热负荷" if not j else "冷负荷") + "    " + peak.strftime("%m 月 %d 日"), 17, MUTED)
    for hour in (0, 4, 8, 12, 16, 20, 23):
        t(1055 + hour * 624 / 23, 655, f"{hour:02d} 时", 15, MUTED, False, "middle")
    sheet.line([(58, 686), (1680, 686)])
    t(58, 733, "03   全年逐时分布", 26, INK, True)
    t(
        1680,
        730,
        "横向按日排列     /     纵向为一天 24 小时     /     冷热负荷共用色阶上限",
        17,
        MUTED,
        False,
        "end",
    )
    x0, width = 166, 1513
    for i, (field, palette, caption) in enumerate([(1, ORANGE, "热负荷"), (3, BLUE, "冷负荷")]):
        top = 776 + i * 193
        cell_h = 6.5
        t(58, top + 18, caption, 17, INK, True)
        t(58, top + 43, "kW", 15, MUTED)
        for hour in (0, 6, 12, 18, 23):
            t(148, top + hour * cell_h + 9, f"{hour:02d}", 13, MUTED, False, "end")
        for j, (when, *values) in enumerate(rows):
            amount = values[field - 1]
            k = 0 if not amount else min(8, math.ceil(amount * 8 / max_kw))
            left = x0 + (j // 24) * width / days
            y = top + when.hour * cell_h
            sheet.rect(
                left,
                y,
                width / days + 0.06,
                cell_h + 0.04,
                palette[k],
                (when.strftime("%m-%d %H:00") + "   " + number(amount) + " kW") if amount else "",
            )
        start = 0
        for month in range(1, 13):
            length = calendar.monthrange(year, month)[1]
            if start:
                x = x0 + width * start / days
                sheet.line([(x, top), (x, top + 24 * cell_h)], BG, 1)
            if i == 0:
                t(
                    x0 + width * (start + length / 2) / days,
                    top + 24 * cell_h + 23,
                    str(month) + " 月",
                    15,
                    MUTED,
                    False,
                    "middle",
                )
            start += length
        for k, c in enumerate(palette):
            sheet.rect(60, top + 143 - k * 10, 22, 10, c)
        t(88, top + 73, f"{max_kw:g}", 13, MUTED)
        t(88, top + 151, "0", 13, MUTED)
    sheet.line([(58, 1152), (1680, 1152)], INK, 1)
    t(58, 1184, "按原表逐时耗量求和，未重复扣减热回收。峰值取首次出现的整点，两个峰值日分别绘制。", 17, MUTED)
    t(58, 1211, "本图为数据后处理，工况、模型和标准适用性须另行核对。", 15, MUTED)
    t(1680, 1205, "Excel   /   SHA-256    " + result["sha256"][:16], 16, MUTED, False, "end")
    return sheet.save(folder)
