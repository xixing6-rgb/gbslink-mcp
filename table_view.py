"""Script-free, opt-in reading view for the tables already selected for local delivery."""

from html import escape

from verify_package import ensure

CSS = """
#tables .reading{display:block}
#tables .reading>details{background:white;border:1px solid var(--rule);margin-top:14px;padding:0 20px}
#tables .reading .links{margin-bottom:14px}
#tables .sheet{border-top:1px solid var(--rule)}
#tables .sheet summary{font-size:14px;padding:12px 0;overflow-wrap:anywhere}
#tables .num{display:inline-block;margin:0 13px 0 8px;color:var(--green);font:13px monospace}
#tables .grid{max-height:64vh;overflow:auto;margin:0 0 16px;overscroll-behavior:contain}
#tables .grid:focus-visible{outline:2px solid var(--green)}
#tables .grid table{display:table;width:max-content;min-width:100%;max-width:none;table-layout:auto;
font-size:14px;line-height:1.5;font-variant-numeric:tabular-nums}
#tables .grid tbody{display:table-row-group}
#tables .grid tr{display:table-row;padding:0}
#tables .grid tr:nth-child(even){background:#f7f9f8}
#tables .grid tr:first-child{background:#e6efe9;font-weight:600}
#tables .grid td{display:table-cell;padding:8px 13px;max-width:28em;min-width:4.2em;
vertical-align:middle;white-space:pre-wrap;overflow-wrap:anywhere;border:1px solid var(--rule)}
#tables .grid td[rowspan]{background:#eff4f0}
#tables .grid .gap{background:var(--paper)}
#tables .grid small{display:block;color:#9c461e;margin:0}
#tables .sheet p{margin:4px 0 10px;color:#8a421d}
@media print{#tables .grid{max-height:none;overflow:visible}#tables .grid table{width:100%;font-size:9px;table-layout:fixed}
#tables .grid td{padding:3px 4px;min-width:0}#tables details[open]{break-inside:auto}}
"""


def _title(table):
    if table.caption:
        return table.caption
    tokens = []
    for cell in table.cells:
        if cell.row > 1 or len(tokens) >= 4:
            break
        heading = " ".join(cell.text.split())
        if heading and heading not in tokens:
            tokens.append(heading)
    label = "　/　".join(tokens) or "见原表"
    return label if len(label) <= 52 else label[:52] + "…"


def _cell(cell):
    if cell.continuation:
        return ""
    across = f' colspan="{cell.width}"' if cell.width > 1 else ""
    down = f' rowspan="{cell.height}"' if cell.height > 1 else ""
    content = escape(cell.text)
    if cell.graphic:
        content += "<small>图形或特殊对象见原文</small>"
    if cell.field:
        content += "<small>域显示值</small>"
    return f"<td{across}{down}>{content}</td>"


def render_tables(tables, budget):
    parts = []

    def emit(html):
        nonlocal budget
        budget -= len(html.encode("utf8"))
        ensure(budget >= 0, "表格原文超过首页容量，请分批或关闭 include_table_text")
        parts.append(html)

    for table in tables:
        title = escape(_title(table))
        emit(
            f'<details class="sheet"><summary><span class="num">{table.number:03d}</span>'
            f"{title}<small>{table.rows} 行 × {table.columns} 列</small></summary>"
        )
        if table.stats()["continued_with_text"]:
            emit("<p>纵向合并的续格含文字，仅展示起始格。请核对原文或单元格明细。</p>")
        emit(
            f'<div class="grid" tabindex="0" aria-label="正文表 {table.number}，可滚动">'
            f'<table aria-label="正文表 {table.number}"><tbody>'
        )
        active = 0
        col = 1
        for cell in table.cells:
            if cell.row != active:
                if active:
                    emit('<td class="gap"></td>' * (table.columns + 1 - col) + "</tr>")
                active = cell.row
                emit("<tr>" + '<td class="gap"></td>' * (cell.col - 1))
            emit(_cell(cell))
            col = cell.col + cell.width
        emit('<td class="gap"></td>' * (table.columns + 1 - col))
        emit("</tr></tbody></table></div></details>")
    return "".join(parts)
