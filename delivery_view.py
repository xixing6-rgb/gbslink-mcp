"""Script-free local index. Only packaged relative links, no original Windows filenames or paths."""

from html import escape
from pathlib import PurePosixPath


CSS = """
:root{--paper:#faf9f5;--ink:#182f32;--muted:#546767;--green:#006e68;--rule:#d1dbd6}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);
font:16px/1.7 "Microsoft YaHei","PingFang SC",sans-serif}
main{width:min(1180px,92vw);margin:auto;padding:44px 0 65px}
header,footer,nav,.links,.meta,.head{display:flex;flex-wrap:wrap;align-items:center;gap:12px 23px}
header,footer,.head{justify-content:space-between}
header{border-bottom:2px solid var(--ink);padding-bottom:16px;font-size:14px;letter-spacing:.08em}
header b,nav a,.module{color:var(--green);font-weight:bold}
h1,h2,h3,p{margin:0}h1{font-size:clamp(30px,4.2vw,52px);line-height:1.3;margin:42px 0 15px;overflow-wrap:anywhere}
h2{margin:0 0 20px;font-size:26px}h3{font-size:19px;line-height:1.5}
p,small,footer,.meta{color:var(--muted)}.intro{max-width:840px}
.metrics{margin:30px 0 18px;display:grid;grid-template-columns:repeat(4,1fr);background:#e7eee9}
.metrics div{padding:18px 25px}.metrics strong{display:block;font-size:32px;font-weight:600;font-variant-numeric:tabular-nums}
.metrics small{font-size:14px}nav{font-size:15px}
a{color:var(--green);text-underline-offset:4px;text-decoration-thickness:1px;overflow-wrap:anywhere}
a:hover,a:focus-visible{color:#a34323}section{margin-top:44px;border-top:1px solid var(--rule);padding-top:23px}
.cards{display:grid;gap:18px;grid-template-columns:repeat(auto-fit,minmax(min(420px,100%),1fr))}
article{background:white;padding:22px;border:1px solid var(--rule);min-width:0;break-inside:avoid}
.module{letter-spacing:.06em;margin-right:10px}.id{font:12px monospace;letter-spacing:.03em;color:var(--muted)}
article p{font-size:14px;margin:8px 0 15px}
.preview{display:grid;gap:14px;margin:19px 0}
.preview img{display:block;width:100%;height:auto;background:var(--paper);border:1px solid #dce2de}
.preview figure{margin:0}figcaption{font-size:14px;color:var(--muted);margin-top:4px}
#pictures .cards{display:block}details{border-top:1px solid var(--rule)}
summary{padding:16px 0;color:var(--ink);cursor:pointer;font-weight:600}
summary:focus-visible{outline:2px solid var(--green);outline-offset:3px}
summary:hover{color:#a34323}summary small{margin-left:16px;font-weight:400}
#pictures .preview{grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:18px}
#pictures img{background:white;object-fit:contain;aspect-ratio:3/2}
#pictures figure{break-inside:avoid}#pictures figcaption{font-size:13px}
#pictures p{font-size:14px;margin-bottom:14px}
.links{font-size:14px;gap:7px 15px}.links a{display:inline-block}
table{width:100%;border-collapse:collapse;table-layout:fixed}th,td{padding:13px 10px;border-bottom:1px solid var(--rule);
text-align:left;vertical-align:top;overflow-wrap:anywhere}th{font-size:14px;background:#e7eee9}
th:first-child{width:17%}th:last-child{width:40%}td p{font-size:14px}
td small{font-size:12px;display:block}td .links{display:flex;gap:6px 18px}
.warn{border-left:3px solid #a94a22;padding:8px 18px;margin:27px 0;background:#f4ede2;color:#604532;font-size:14px}
footer{font-size:14px;border-top:2px solid var(--ink);padding-top:17px}
@media(max-width:670px){main{padding-top:22px}.metrics{grid-template-columns:repeat(2,1fr)}
.metrics div{padding:9px 15px}.metrics strong{font-size:25px}
table,tbody,tr,td{display:block}thead{display:none}tr{border-bottom:1px solid var(--rule);padding:8px 0}
td{padding:4px 0;border:0}td small{display:inline;margin-left:12px}header{gap:5px}article{padding:14px}}
@media print{body{background:white;font-size:12px}main{width:100%;padding:0}
h1{font-size:28px;margin-top:20px}.cards{display:block}article{padding:12px;margin-bottom:14px}
nav{display:none}h2,h3{break-after:avoid}tr,figure,.metrics{break-inside:avoid}img{max-height:15cm;object-fit:contain}
a{color:inherit}.preview{grid-template-columns:repeat(auto-fit,minmax(250px,1fr))}}
"""


def summary(items):
    files = [f for e in items for f in e["files"]]
    return dict(
        modules=len(set(t["module"] for t in items)),
        receipts=len(items),
        files=len(files),
        bytes=sum(f["bytes"] for f in files),
        pdf_pages=sum(f.get("pages", 0) for f in files),
    )


def links(entry):
    inside = []
    for item in entry["files"]:
        path = item["file"]
        ext = PurePosixPath(path).suffix.lstrip(".").upper()
        suffix = f" · {item['pages']} 页" if "pages" in item else ""
        label = escape(item["label"])
        typ = "" if label.upper().endswith(ext) else " " + ext
        download = "" if ext in {"PNG", "JPG", "JPEG", "BMP", "PDF"} else " download"
        inside.append(f'<a href="{path}"{download}>{label}{typ}{suffix}</a>')
    return '<div class="links">' + "".join(inside) + "</div>"


def render(data, inline_tables=None):
    css = CSS
    if inline_tables:
        from table_view import CSS as TABLE_CSS
        css += TABLE_CSS
    stats = summary(data["entries"])
    title = escape(data["title"])
    groups = {"docs": ("报告与转换件", []), "tables": ("报告正文表格", []), "plots": ("数据重绘与源表", []),
              "pictures": ("报告正文原图", []), "files": ("图纸与候选文件", [])}
    for entry in data["entries"]:
        name = entry["category"]
        if name == "报告原图":
            bucket = "pictures"
        elif name == "报告表格":
            bucket = "tables"
        elif name in ("原生报告", "WPS 转换"):
            bucket = "docs"
        else:
            bucket = "plots" if name.endswith("重绘") else "files"
        groups[bucket][1].append(entry)
    nav = []
    sections = []
    for anchor, (headline, entries) in groups.items():
        if not entries:
            continue
        nav.append(f'<a href="#{anchor}">{headline}</a>')
        parts = [f'<section id="{anchor}"><h2>{headline}</h2>']
        if anchor == "pictures":
            count = sum(len(e["files"]) for e in entries)
            parts.append(f"<p>共 {count} 张。展开模块后，点图查看原尺寸。序号按正文图片首次引用排列，可能含标识和示意图。</p>")
        if anchor == "tables":
            count = sum(e["table_count"] for e in entries)
            parts.append(f"<p>共选取 {count} 张表。CSV 由 Word 正文转出，表号按出现顺序排列。单元格明细按原始行列记录，纵向续格不应重复计入合计。</p>")
        if anchor == "docs":
            parts.append(
                "<table><thead><tr><th>模块与任务</th><th>文稿来源</th><th>打开文件</th></tr></thead><tbody>"
            )
        elif anchor == "tables" and inline_tables:
            parts.append('<div class="reading">')
        else:
            parts.append('<div class="cards">')
        for entry in entries:
            badge = f'<span class="module">{escape(entry["module"])}</span>'
            rid = f'<small class="id">{entry["id"][:12]}</small>'
            desc = escape(entry["detail"])
            if anchor == "docs":
                parts.append(f"<tr><td>{badge}{rid}</td><td><p>{desc}</p></td><td>{links(entry)}</td></tr>")
                continue
            if anchor == "tables" and inline_tables:
                content = inline_tables[entry["id"]]
                parts.append(
                    f'<details><summary>{badge}{entry["table_count"]} 张表{rid}</summary>'
                    f'<p>{desc}</p>{links(entry)}{content}</details>'
                )
                continue
            images = [f for f in entry["files"] if f.get("image_format") in ("PNG", "JPEG", "BMP")]
            preview = ""
            if images:
                figs = []
                for image in images:
                    file = image["file"]
                    caption = escape(image["label"])
                    if anchor == "pictures":
                        caption += f'　{image["width"]} × {image["height"]} · {image["image_format"]}'
                    figs.append(
                        f'<figure><a href="{file}"><img loading="lazy" width="{image["width"]}" height="{image["height"]}" src="{file}" alt="{caption}"></a><figcaption>{caption}</figcaption></figure>'
                    )
                preview = '<div class="preview">' + "".join(figs) + "</div>"
            if anchor == "pictures":
                parts.append(f'<details><summary>{badge}{len(images)} 张{rid}</summary><p>{desc}</p>{preview}</details>')
                continue
            parts.append(
                f'<article><div class="head"><h3>{badge}{escape(entry["category"])}</h3>{rid}</div><p>{desc}</p>{preview}{links(entry)}</article>'
            )
        parts.append(("</tbody></table>" if anchor == "docs" else "</div>") + "</section>")
        sections.append("".join(parts))
    metrics = "".join(
        f"<div><strong>{stats[k]:,}</strong><small>{label}</small></div>"
        for k, label in [
            ("modules", "涉及模块"),
            ("receipts", "已选任务"),
            ("files", "成果文件"),
            ("pdf_pages", "PDF 总页数"),
        ]
    )
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{title} · GBSLink</title><style>{css}</style></head><body><main>
<header><b>GBSLINK　 /　 LOCAL</b><span>斯维尔绿建　·　本机成果核对</span></header>
<h1>{title}</h1><p class="intro">本目录按任务号整理。文件摘要与格式已核对。不同任务可能来自不同图纸、地点和工况，须分别复核。图表保留源数据的单位及统计范围。</p>
<div class="metrics">{metrics}</div><nav>{"".join(nav)}</nav>{"".join(sections)}
<p class="warn">任务回执和文件校验不能证明工程达标。原生文稿与数据可能保留路径、项目或个人信息，分享前请检查内容。请先解压完整目录，再打开本页。</p>
<footer><span>本地副本　 /　 未作合规判定</span><div class="links"><a href="manifest.json">任务清单</a><a href="SHA256SUMS.txt">文件校验表</a></div></footer>
</main></body></html>"""
