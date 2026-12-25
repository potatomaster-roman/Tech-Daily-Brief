#!/usr/bin/env python3
"""科技早报 v2：把一期 JSON 内容渲染成网页，并在发布前做质量检查。

用法
  python3 pipeline/build.py data/issues/2026-12-25.json            检查并生成网页
  python3 pipeline/build.py data/issues/2026-12-25.json --check    只检查
  python3 pipeline/build.py data/issues/2026-12-25.json --publish  生成网页，并更新首页、判断台账、查重库
  追加 --pdf 路径.pdf  同时导出 PDF（需要 Python playwright）
  python3 pipeline/build.py --history GPT-6.3 源杰科技              查往期是否写过，识别旧闻

检查分两级：错误（FAIL）会阻止生成；提醒（WARN）需要逐条看过再决定。
字段说明见 pipeline/SPEC.md。
"""
import ast, datetime as dt, html, json, math, operator, os, re, sys
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)

# ---------------------------------------------------------------- 来源分级
PRIMARY = re.compile(
    r"(^|\.)(sec\.gov|govinfo\.gov|congress\.gov|house\.gov|senate\.gov|bis\.gov|bis\.doc\.gov|federalregister\.gov|whitehouse\.gov|"
    r"commerce\.gov|ecfr\.gov|law\.cornell\.edu|treasury\.gov|ustr\.gov|cninfo\.com\.cn|sse\.com\.cn|szse\.cn|hkexnews\.hk|mofcom\.gov\.cn|miit\.gov\.cn|"
    r"ndrc\.gov\.cn|fmprc\.gov\.cn|mfa\.gov\.cn|gov\.cn|trendforce\.com|trendforce\.cn|openai\.com|anthropic\.com|nvidia\.com|amd\.com|"
    r"intel\.com|micron\.com|asml\.com|tsmc\.com|skhynix\.com|samsung\.com|broadcom\.com|semi\.org|arxiv\.org|github\.com|huggingface\.co|"
    r"businesswire\.com|prnewswire\.com|globenewswire\.com|q4cdn\.com|hf\.co|deepseek\.com|dart\.fss\.or\.kr|twse\.com\.tw|mops\.twse\.com\.tw)$")
TIER1 = re.compile(
    r"(^|\.)(reuters\.com|bloomberg\.com|ft\.com|wsj\.com|nytimes\.com|theinformation\.com|cnbc\.com|apnews\.com|abcnews\.com|axios\.com|nbcnews\.com|"
    r"nikkei\.com|caixin\.com|stcn\.com|cs\.com\.cn|cnstock\.com|cls\.cn|yicai\.com|thepaper\.cn|21jingji\.com|digitimes\.com|semianalysis\.com|"
    r"sedaily\.com|koreajoongangdaily\.com|thelec\.net|finance\.yahoo\.com|cnr\.cn|chinanews\.com\.cn|eetasia\.com)$")
WEAK = re.compile(
    r"(^|\.)(247wallst\.com|gurufocus\.com|benzinga\.com|vlsi\.kr|chipdispatch\.com|marketbeat\.com|thecompanychronicle\.com|unusualwhales\.com|"
    r"vistapglobal\.com|mlq\.ai|fool\.com|aiweekly\.co|invezz\.com|price-target\.com|tikr\.com|cryptobriefing\.com|fourweekmba\.com|"
    r"financefeeds\.com|tokenpost\.com|kalkine\.com|aibriefs\.news|startupfortune\.com)$")
def tier(u):
    h = urlparse(u).netloc.lower().split(":")[0]
    h = h[4:] if h.startswith("www.") else h
    return 1 if PRIMARY.search(h) else 2 if TIER1.search(h) else 4 if WEAK.search(h) else 3

# ---------------------------------------------------------------- 文字标记
def esc(s): return html.escape(str(s), quote=True)
def rich(s, sid=None):
    """支持 **加粗**、[1] 或 [1,3] 引用编号、[[文字|网址]] 链接。"""
    t = esc(s)
    t = re.sub(r"\[\[([^|\]]+)\|(https?://[^\]\s]+)\]\]", r'<a href="\2" target="_blank" rel="noopener">\1</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    if sid:
        def cite(m):
            ns = [x.strip() for x in m.group(1).split(",")]
            return "<sup>" + ",".join(f'<a href="#{sid}-s{n}">{n}</a>' for n in ns) + "</sup>"
        t = re.sub(r"\[(\d+(?:\s*,\s*\d+)*)\]", cite, t)
    return t
def chg_cls(v):
    v = str(v).strip()
    return "up" if v.startswith("+") else "down" if v[:1] in "-−" and len(v) > 1 else ""

# ---------------------------------------------------------------- 图表
def nice(lo, hi, n=4):
    span = (hi - lo) or 1; raw = span / n; mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    a = math.floor(lo / step) * step; b = math.ceil(hi / step) * step
    out = []; x = a
    while x <= b + step / 1e6: out.append(round(x, 10)); x += step
    return out
def fmt(v, d=None):
    if d is not None: return f"{v:,.{d}f}"
    return f"{v:,.0f}" if abs(v) >= 1000 or float(v).is_integer() else f"{v:,.2f}".rstrip("0").rstrip(".")

def line_svg(b, W, cls):
    H = 250 if W > 500 else 230; L, R, T, B = (52, 96, 18, 34) if W > 500 else (42, 60, 18, 34); fs = 13 if W > 500 else 12
    xs = b["x"]; ser = b["series"]; cols = ["var(--s1)", "var(--s2)", "var(--s0)"]; dg = b.get("digits")
    vals = [v for s in ser for v in s["y"] if v is not None] + [r["v"] for r in b.get("refs", [])]
    ticks = nice(min(vals) if not b.get("zero") else 0, max(vals)); lo, hi = ticks[0], ticks[-1]
    pos = b.get("pos") or list(range(len(xs))); p0, p1 = pos[0], pos[-1]
    X = lambda i: L + (pos[i] - p0) / ((p1 - p0) or 1) * (W - L - R); Y = lambda v: T + (hi - v) / (hi - lo) * (H - T - B)
    o = [f'<svg class="{cls}" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(b["title"])}">']
    for t in ticks:
        o.append(f'<line x1="{L}" x2="{W-R}" y1="{Y(t):.1f}" y2="{Y(t):.1f}" stroke="var(--line)" stroke-width="1"/>'
                 f'<text x="{L-8}" y="{Y(t)+4:.1f}" font-size="{fs}" text-anchor="end">{fmt(t)}</text>')
    step = 1 if W > 500 or len(xs) <= 4 else math.ceil(len(xs) / 4)
    lastx = -99; gap = 62 if W > 500 else 52; end = X(len(xs) - 1)
    for i, x in enumerate(xs):
        if i != len(xs) - 1 and (i % step or X(i) - lastx < gap or end - X(i) < gap): continue
        lastx = X(i); o.append(f'<text x="{X(i):.1f}" y="{H-10}" font-size="{fs}" text-anchor="middle">{esc(x)}</text>')
    for r in b.get("refs", []):
        o.append(f'<line x1="{L}" x2="{W-R}" y1="{Y(r["v"]):.1f}" y2="{Y(r["v"]):.1f}" stroke="var(--ink-2)" stroke-width="1.5" stroke-dasharray="6 4"/>'
                 f'<text x="{L+6}" y="{Y(r["v"])-7:.1f}" font-size="{fs}">{esc(r["label"])}</text>')
    for k, s in enumerate(ser):
        pts = [(X(i), Y(v), v, i) for i, v in enumerate(s["y"]) if v is not None]; c = cols[k]
        o.append(f'<polyline fill="none" stroke="{c}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" points="' + " ".join(f"{a:.1f},{q:.1f}" for a, q, _, _ in pts) + '"/>')
        for j, (a, q, v, i) in enumerate(pts):
            o.append(f'<circle cx="{a:.1f}" cy="{q:.1f}" r="4.5" fill="{c}" stroke="#fff" stroke-width="2"><title>{esc(s["name"])} {esc(xs[i])}：{fmt(v,dg)}</title></circle>')
            if j == 0 and len(pts) > 1:
                o.append(f'<text x="{a:.1f}" y="{q-11:.1f}" font-size="{fs}" text-anchor="{"start" if a<L+20 else "middle"}" style="fill:var(--ink)">{fmt(v,dg)}</text>')
            if j == len(pts) - 1:
                o.append(f'<text x="{a+10:.1f}" y="{q+4+s.get("dy",0):.1f}" font-size="{fs}" font-weight="700" style="fill:var(--ink)">{fmt(v,dg)}</text>')
    return "".join(o) + "</svg>"

def legend(names, cols=("var(--s1)", "var(--s2)", "var(--s0)")):
    return '<div class="lg">' + "".join(f'<span style="--c:{cols[i]}">{esc(n)}</span>' for i, n in enumerate(names)) + "</div>" if len(names) > 1 else ""

def fig(b, inner, sid, table=""):
    d = f'<details class="data"><summary>查看数据</summary>{table}</details>' if table else ""
    return (f'<figure><figcaption>{rich(b["title"], sid)}</figcaption>' + (f'<div class="unit">{rich(b["unit"], sid)}</div>' if b.get("unit") else "")
            + inner + (f'<div class="fn">{rich(b["note"], sid)}</div>' if b.get("note") else "") + d + "</figure>")

def block(b, sid):
    k = b["type"]
    if k == "p": return f'<p>{rich(b["text"], sid)}</p>'
    if k == "h": return f'<h3>{rich(b["text"], sid)}</h3>'
    if k == "view": return f'<div class="view {"warn" if b.get("tone")=="warn" else ""}"><div class="h">{rich(b["title"], sid)}</div><p>{rich(b["text"], sid)}</p></div>'
    if k == "cases":
        return '<div class="cases">' + "".join(f'<div><div class="h">{rich(c["h"], sid)}</div>{rich(c["text"], sid)}</div>' for c in b["items"]) + "</div>"
    if k == "line":
        rows = "".join("<tr><td>" + esc(x) + "</td>" + "".join(f'<td class="r">{fmt(s["y"][i], b.get("digits")) if s["y"][i] is not None else "—"}</td>' for s in b["series"]) + "</tr>" for i, x in enumerate(b["x"]))
        tb = "<table><tr><th></th>" + "".join(f'<th class="r">{esc(s["name"])}</th>' for s in b["series"]) + f"</tr>{rows}</table>"
        return fig(b, legend([s["name"] for s in b["series"]]) + line_svg(b, 860, "wid") + line_svg(b, 340, "nar"), sid, tb)
    if k == "bars":
        names = b.get("series") or [""]; g = len(names); allv = [v for r in b["rows"] for v in r["v"] if v is not None]
        lo, hi = min(0, min(allv)), max(0, max(allv)); padL = 13 if lo < 0 else 0; padR = 15; sc = (100 - padL - padR) / ((hi - lo) or 1)
        z = padL + (0 - lo) * sc; cols = ["var(--s1)", "var(--s2)", "var(--s0)"]; o = ['<div class="hb">']
        for r in b["rows"]:
            o.append(f'<div class="lab">{rich(r["name"], sid)}</div><div class="trk" style="height:{g*18}px"><div class="z" style="left:{z:.2f}%"></div>')
            for j, v in enumerate(r["v"]):
                if v is None: continue
                w = abs(v) * sc; left = z if v >= 0 else z - w; c = r.get("color") or cols[j]; txt = b.get("fmt", "{}").format(fmt(v, b.get("digits")) if v < 0 or not b.get("sign") else "+" + fmt(v, b.get("digits")))
                rad = "0 4px 4px 0" if v >= 0 else "4px 0 0 4px"
                o.append(f'<div class="b" style="left:{left:.2f}%;width:{w:.2f}%;top:{j*18}px;background:{c};border-radius:{rad}"></div>')
                o.append(f'<div class="v" style="top:{j*18}px;{"left:calc(%.2f%% + 7px)"%(left+w) if v>=0 else "right:calc(%.2f%% + 7px)"%(100-left)}">{esc(txt)}</div>')
            o.append("</div>")
        return fig(b, legend(names) + "".join(o) + "</div>", sid)
    if k == "table":
        al = b.get("align") or [""] * len(b["cols"]); hl = b.get("highlight", []); sg = set(b.get("signed", []))
        th = "".join(f'<th class="{a}">{rich(c, sid)}</th>' for c, a in zip(b["cols"], al))
        tr = "".join(f'<tr class="{"hl" if i in hl else ""}">' + "".join(f'<td class="{a} {chg_cls(c) if j in sg else ""}">{rich(c, sid)}</td>' for j, (c, a) in enumerate(zip(r, al))) + "</tr>" for i, r in enumerate(b["rows"]))
        return fig(b, f'<div class="tbl"><table class="{"wide" if len(b["cols"])>3 else ""}"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div>', sid)
    if k == "heat":
        fl = [abs(v) for r in b["rows"] for v in r["v"]]; m = max(fl) or 1; o = []
        for r in b["rows"]:
            c = "".join(f'<td style="background:color-mix(in srgb,{"#2A62B8" if (v>=0)!=bool(b.get("warnpos")) else "#C2701C"} {8+34*abs(v)/m:.0f}%,#fff)">{b.get("fmt","{}").format(fmt(v,b.get("digits")) if not b.get("sign") or v<0 else "+"+fmt(v,b.get("digits")))}</td>' for v in r["v"])
            o.append(f'<tr><td>{rich(r["name"], sid)}</td>{c}</tr>')
        return fig(b, '<div class="tbl"><table class="heat"><thead><tr>' + "".join(f"<th>{rich(c, sid)}</th>" for c in b["cols"]) + "</tr></thead><tbody>" + "".join(o) + "</tbody></table></div>", sid)
    raise ValueError("未知区块类型 " + k)

# ---------------------------------------------------------------- 页面
def srcs(lst):
    return "、".join(f'<a href="{esc(s["u"])}" target="_blank" rel="noopener">{esc(s["t"])}</a>' for s in lst)
def conv(c):
    n = {"高": 3, "中": 2, "低": 1}[c]
    return f'<span class="conv"><i>{"".join("<s class=on></s>" if i<n else "<s></s>" for i in range(3))}</i>把握程度{c}</span>'

def page(d, ledger):
    m = d["meta"]; o = []; nav = [("top", "今日重点")]
    o.append(f'<header class="lead"><h1>{"，".join("<span>"+rich(x)+"</span>" for x in d["headline"].split("，")).replace("</span>，","，</span>")}</h1><div class="lede">' + "".join(f"<p>{rich(p)}</p>" for p in d["lede"]) + "</div>"
             f'<div class="meta">{rich(m["coverage"])}<br>生成时间：北京时间 {esc(m["gen_time"])}。涨跌颜色为红涨绿跌。</div></header>')
    o.append('<section id="top"><h2>今日重点，按对投资判断的影响排序</h2><ol class="top5">')
    for i, t in enumerate(d["top"], 1):
        tk = "".join(f'<div class="tk"><b>{lab}</b>　{esc("、".join(t[k]))}</div>' for k, lab in (("up", "相对受益"), ("down", "相对承压")) if t.get(k))
        ti = f'<a href="#{t["ref"]}">{rich(t["title"])}</a>' if t.get("ref") else rich(t["title"])
        o.append(f'<li><div class="rk">{i}</div><div><div class="t">{ti}</div><div class="when">{esc(t["when"])}</div><div class="ev">{rich(t["evidence"])}</div></div>'
                 f'<div class="jd">{conv(t["conviction"])}<div>{rich(t["judgement"])}</div>{tk}</div></li>')
    o.append("</ol></section>")
    if d.get("changes"):
        nav.append(("changes", "判断变化"))
        o.append('<section id="changes"><h2>较上一期的判断变化</h2><div class="chg">' + "".join(
            f'<div><div class="k">{rich(c["topic"])}</div><div class="was">此前：{rich(c["prev"])}</div><div>现在：{rich(c["now"])}</div></div>' for c in d["changes"]) + "</div></section>")
    mk = d["market"]; nav.append(("market", "市场"))
    o.append(f'<section id="market"><h2>{rich(mk["title"])}</h2>' + "".join(block(b, "market") for b in mk["blocks"]) + sources("market", mk["sources"]) + "</section>")
    for x in d["deep"]:
        nav.append((x["id"], x["nav"]))
        o.append(f'<section class="deep" id="{x["id"]}"><h2>{rich(x["title"])}</h2><div class="when">{esc(x["when"])}</div>' + "".join(block(b, x["id"]) for b in x["blocks"]) + sources(x["id"], x["sources"]) + "</section>")
    nav.append(("scan", "全景扫描")); n = sum(len(g["items"]) for g in d["scan"])
    o.append(f'<section class="scan" id="scan"><h2>全景扫描，{n} 条</h2><div class="sub">按产业链排列。<span class="legend-h"><b>底纹标记</b>为高重要度。</span></div>'
             '<label class="flt"><input type="checkbox" onchange="document.getElementById(\'scan\').classList.toggle(\'only\',this.checked)">只看高重要度</label>')
    for g in d["scan"]:
        o.append(f'<h3>{esc(g["group"])}</h3><ul>')
        for it in g["items"]:
            o.append(f'<li class="{"h" if it["lvl"]=="高" else ""}"><div class="d">{esc(it["d"])}</div><div><span class="w">{rich(it["who"])}</span>　{rich(it["text"])}'
                     + (f'<span class="so"> {rich(it["so"])}</span>' if it.get("so") else "") + f' <span class="s">{srcs(it["src"])}</span></div></li>')
        o.append("</ul>")
    o.append("</section>")
    if d.get("leads"):
        nav.append(("leads", "待核线索"))
        rows = "".join(f'<tr><td>{rich(l["claim"])}</td><td>{esc(l["origin"])}</td><td>{esc(l["grade"])}</td><td>{rich(l["check"])}</td><td>{srcs(l["src"])}</td></tr>' for l in d["leads"])
        o.append('<section id="leads"><h2>待核线索</h2><div class="sub">来自社交平台、独立研究、专家与供应链渠道，尚未得到公司或一手文件确认，不作为结论依据。</div>'
                 f'<div class="tbl"><table class="wide"><thead><tr><th>线索</th><th>渠道</th><th>可信度</th><th>核验办法</th><th>出处</th></tr></thead><tbody>{rows}</tbody></table></div></section>')
    if d.get("street"):
        nav.append(("street", "卖方动作"))
        rows = "".join(f'<tr><td>{rich(s["name"])}</td><td>{esc(s["firm"])}</td><td>{rich(s["action"])}</td><td class="nw">{esc(s["d"])}</td><td>{rich(s["note"])} <span class="s">{srcs(s["src"])}</span></td></tr>' for s in d["street"])
        o.append(f'<section id="street"><h2>卖方观点与目标价</h2><div class="tbl"><table class="wide"><thead><tr><th>标的</th><th>机构</th><th>动作</th><th>日期</th><th>要点</th></tr></thead><tbody>{rows}</tbody></table></div></section>')
    if ledger:
        nav.append(("ledger", "判断台账"))
        lab = {"open": "跟踪中", "hit": "已验证", "miss": "已证伪", "changed": "已修正"}
        rows = "".join(f'<tr><td>{rich(l["statement"])}</td><td class="nw">{esc(l["date"][2:].replace("-","."))}</td><td>{rich(l["metric"])}</td><td class="nw">{esc(l["check_by"][2:].replace("-","."))}</td><td><span class="st">{lab[l["status"]]}</span>{"："+rich(l["update"]) if l.get("update") else ""}</td></tr>' for l in ledger)
        o.append(f'<section id="ledger"><h2>判断台账</h2><div class="sub">每条判断都写明检验指标和日期，到期后公布对错。</div><div class="tbl"><table class="wide"><thead><tr><th>判断</th><th>提出</th><th>检验指标</th><th>检验时间</th><th>状态</th></tr></thead><tbody>{rows}</tbody></table></div></section>')
    nav.append(("next", "研究安排"))
    rows = "".join(f'<tr><td>{rich(a["target"])}</td><td>{rich(a["ask"])}</td><td>{rich(a["change"])}</td></tr>' for a in d["actions"])
    cal = "".join(f'<tr><td class="n">{esc(c["d"])}</td><td>{rich(c["e"])}</td><td>{rich(c["w"])}</td></tr>' for c in d["calendar"])
    o.append(f'<section id="next"><h2>研究安排与日历</h2><h3>建议优先核实的问题</h3><div class="tbl"><table class="wide"><thead><tr><th>对象</th><th>需要问清的问题</th><th>什么结果会改变判断</th></tr></thead><tbody>{rows}</tbody></table></div>'
             f'<h3>未来两周日历</h3><div class="tbl"><table><thead><tr><th>日期</th><th>事件</th><th>关注点</th></tr></thead><tbody>{cal}</tbody></table></div></section>')
    pdf = f'<a href="{esc(m["pdf"])}">下载 PDF</a>　' if m.get("pdf") else ""
    head = f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>科技早报 {esc(m["date"])} | 第{m["issue"]}期 · by potatomaster</title>
<meta name="description" content="{esc(re.sub(r"[*]", "", d["headline"]))}">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;700&family=Noto+Sans+SC:wght@400;700;900&display=swap" rel="stylesheet">
<link rel="stylesheet" href="../../assets/enhance.css?v=2"><link rel="stylesheet" href="../../assets/brief.css?v=1">
<script src="../../assets/enhance.js?v=2" defer></script>
</head><body>
<div class="bar"><div class="in"><span>科技早报　{esc(m["date"])}　第{m["issue"]}期 · by potatomaster</span><span>{pdf}<a href="../../index.html">返回首页</a></span></div></div>
<nav class="nav" aria-label="章节"><div class="in">{"".join(f'<a href="#{i}">{esc(t)}</a>' for i, t in nav)}</div></nav>
<main class="wrap">'''
    return head + "".join(o) + f'<footer class="foot">{"<br>".join(rich(x) for x in d["method"])}<br>本内容基于公开资料整理，不构成任何投资建议，仅供学习参考。</footer></main>\n<pre id="group-text" hidden>\n{esc(d["group_text"].strip())}\n</pre>\n</body></html>\n'

def sources(sid, lst):
    li = "".join(f'<li id="{sid}-s{i}"><span>{i}</span><div><a href="{esc(s["u"])}" target="_blank" rel="noopener">{esc(s["t"])}</a>{"，"+esc(s["d"]) if s.get("d") else ""}{"<span class=pri>一手</span>" if tier(s["u"])==1 else ""}</div></li>' for i, s in enumerate(lst, 1))
    return f'<div class="src"><ol>{li}</ol></div>'

# ---------------------------------------------------------------- 质量检查
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow, ast.USub: operator.neg}
def calc(e):
    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)): return n.value
        if isinstance(n, ast.BinOp): return OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp): return OPS[type(n.op)](ev(n.operand))
        raise ValueError("算式只能含数字和四则运算")
    return ev(ast.parse(e, mode="eval").body)

BANNED = ["验证点是", "风险是", "后续看", "机制层", "事实层", "验证层", "未检索到", "今日该板块无", "暂无公司事件", "两个口径", "值得关注的是", "总的来说", "综上所述", "众所周知",
          "怎么读", "一图看懂", "打不过", "赋能", "抓手", "闭环", "拐点已至", "重磅", "炸裂", "王炸", "引爆"]

def walk(x, path=""):
    if isinstance(x, dict):
        for k, v in x.items():
            if k in ("u", "calc", "id", "ref", "key", "css", "pdf"): continue
            yield from walk(v, f"{path}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x): yield from walk(v, f"{path}[{i}]")
    elif isinstance(x, str): yield path, x

def check(d, seen):
    E, W = [], []; date = dt.date.fromisoformat(d["meta"]["date"])
    for p, s in walk(d):
        for b in BANNED:
            if re.search(r"(^|[。；→])风险是" if b == "风险是" else re.escape(b), s): E.append(f"套话「{b}」：{p}")
        if "{{" in s or "TODO" in s: E.append(f"占位符：{p}")
        if "！" in s: E.append(f"感叹号：{p}")
    if not 12 <= len(d["headline"]) <= 40: E.append(f"主标题应为 12-40 字的结论，现为 {len(d['headline'])} 字")
    ll = sum(map(len, d["lede"]))
    if not 120 <= ll <= 420: E.append(f"导语应为 120-420 字，现为 {ll} 字")
    if not 4 <= len(d["top"]) <= 6: E.append("今日重点应为 4-6 条")
    ids = {x["id"] for x in d["deep"]}
    for t in d["top"]:
        if t.get("ref") and t["ref"] not in ids | {"scan", "market"}: E.append(f"重点「{t['title']}」指向不存在的专题")
        if len(t["judgement"]) < 25: E.append(f"重点「{t['title']}」的判断过短")
        if not (t.get("up") or t.get("down")): W.append(f"重点「{t['title']}」没有写明受影响标的")
    lo = 1 if d["meta"].get("light") else 2 if date.weekday() in (6, 0) else 3
    if not lo <= len(d["deep"]) <= 5: E.append(f"专题应为 {lo}-5 篇")
    allu = []
    for x in d["deep"] + [dict(d["market"], id="market", title="市场")]:
        n = len(x["sources"]); allu += [s["u"] for s in x["sources"]]; txt = "\n".join(s for _, s in walk(x["blocks"]))
        cited = {int(i) for m in re.findall(r"\[(\d+(?:\s*,\s*\d+)*)\]", txt) for i in m.split(",")}
        if cited - set(range(1, n + 1)): E.append(f"专题「{x['title']}」引用了不存在的来源 {sorted(cited - set(range(1, n + 1)))}")
        if set(range(1, n + 1)) - cited: W.append(f"专题「{x['title']}」有来源未在正文引用 {sorted(set(range(1, n + 1)) - cited)}")
        if x["id"] == "market": continue
        kinds = {b["type"] for b in x["blocks"]}
        if not kinds & {"line", "bars", "heat", "table"}: E.append(f"专题「{x['title']}」没有图表或数据表")
        if not any(b["type"] in ("view", "cases") for b in x["blocks"]): E.append(f"专题「{x['title']}」没有投资判断")
        if n < 3: E.append(f"专题「{x['title']}」来源少于 3 个")
        if not any(tier(s["u"]) == 1 for s in x["sources"]): (E if len([y for y in d["deep"] if not any(tier(s["u"]) == 1 for s in y["sources"])]) > 1 else W).append(f"专题「{x['title']}」没有一手来源")
        if not x.get("calc"): W.append(f"专题「{x['title']}」没有自行测算")
    for x in d["deep"]:
        for c in x.get("calc", []):
            try: v = calc(c["expr"])
            except Exception as ex: E.append(f"算式无法计算 {c['expr']}：{ex}"); continue
            if abs(v - c["is"]) > c.get("tol", 0.06 if abs(c["is"]) < 100 else 0.6): E.append(f"测算不符「{c['what']}」：{c['expr']} = {v:.3f}，正文写 {c['is']}")
    items = [(g["group"], i) for g in d["scan"] for i in g["items"]]
    light = d["meta"].get("light")  # 节假日或信息清淡日：写明原因，放宽数量，不允许凑数
    need = 12 if light else 14 if date.weekday() in (6, 0) else 24
    if len(items) < need: E.append(f"全景扫描 {len(items)} 条，低于 {need} 条")
    if not any("A股" in g["group"] or "国产" in g["group"] for g in d["scan"]): E.append("全景扫描缺少 A股/港股或国产链分组")
    for g, i in items:
        allu += [s["u"] for s in i["src"]]
        if not i["src"]: E.append(f"扫描条目「{i['who']}」没有来源")
        mth = re.match(r"(\d{1,2})[./](\d{1,2})", i["d"])
        if not mth: E.append(f"扫描条目「{i['who']}」缺日期"); continue
        mo, da = map(int, mth.groups()); y = date.year - (1 if mo > date.month + 1 else 0); age = (date - dt.date(y, mo, da)).days
        if age > 4 and not i.get("why_now"): E.append(f"扫描条目「{i['who']}」发生在 {age} 天前，超出窗口；若有新进展请写 why_now")
        if age < 0: E.append(f"扫描条目「{i['who']}」日期晚于发布日")
        old = seen.get(i["key"])
        if old and old["date"] != d["meta"]["date"] and not i.get("why_now"): E.append(f"「{i['key']}」已在 {old['date']} 期报道过；没有新进展就删除，有则写 why_now")
    for l in d.get("leads", []):
        allu += [s["u"] for s in l["src"]]
        if l["grade"] not in ("较高", "中", "低"): E.append("线索可信度只能是 较高/中/低")
    for s in d.get("street", []): allu += [x["u"] for x in s["src"]]
    for u in allu:
        if not re.match(r"https?://[^\s]+\.[^\s]+", u): E.append(f"网址格式错误 {u}")
    n = len(allu); c = [sum(tier(u) == k for u in allu) for k in (1, 2, 3, 4)]
    if c[0] / n < .20: E.append(f"一手来源占比 {c[0]/n:.0%}，低于 20%")
    if c[3] / n > .20: E.append(f"低质量聚合站占比 {c[3]/n:.0%}，高于 20%")
    hosts = {}
    for u in allu: k = urlparse(u).netloc; hosts[k] = hosts.get(k, 0) + 1
    k = max(hosts, key=hosts.get)
    if hosts[k] / n > .15: W.append(f"来源过度集中：{k} 占 {hosts[k]/n:.0%}，请追溯其引用的原文")
    # 晨会文字版：直接发群的纯文本，由 enhance.js 生成右下角按钮
    gt = d.get("group_text", "").strip(); gl = gt.split("\n")
    if not gt: E.append("缺少晨会文字版 group_text")
    else:
        if not re.match(r"科技晨会 \| \d{4}年\d{1,2}月\d{1,2}日（周[一二三四五六日]）$", gl[0]): E.append("晨会文字版第一行应为：科技晨会 | YYYY年M月D日（周X）")
        elif "一二三四五六日"[date.weekday()] != gl[0][-2]: E.append("晨会文字版的星期与发布日不符")
        if len(gl) < 2 or not gl[1].startswith("统计区间："): E.append("晨会文字版第二行应为统计区间")
        if re.search(r"\*\*|https?://|^#|[\U0001F300-\U0001FAFF]", gt, re.M): E.append("晨会文字版不得含 Markdown、链接或表情")
        if not re.search(r"^总结$", gt, re.M) or not re.search(r"^日历", gt, re.M): E.append("晨会文字版缺少“总结”或“日历”")
        elif not 8 <= len(re.findall(r"^\d+）", gt.split("\n总结")[0], re.M)) <= 16: W.append("晨会文字版新闻条数建议 10-14 条")
        if re.search(r"^[一二三四]、", gt, re.M): E.append("晨会文字版不设一、二、三分节")
        if not 700 <= len(re.sub(r"\s", "", gt)) <= 1900: W.append(f"晨会文字版 {len(re.sub(chr(92)+'s', '', gt))} 字，建议 1000-1500 字")
    if not any("成交额" in b.get("title", "") for b in d["market"]["blocks"]) and not light: W.append("市场部分缺少成交额前十")
    tot = sum(len(re.sub(r"\s|\*\*|\[\[|\]\]", "", s)) for p, s in walk(d) if ".sources" not in p and ".src" not in p and "group_text" not in p)
    if tot > 15000: W.append(f"全文 {tot} 字，偏长，考虑删减扫描或专题")
    return E, W, dict(来源总数=n, 一手=c[0], 权威媒体=c[1], 其他=c[2], 聚合站=c[3], 扫描条数=len(items), 专题=len(d["deep"]), 全文字数=tot,
                      图表数=sum(b["type"] in ("line", "bars", "heat") for x in d["deep"] + [d["market"]] for b in x["blocks"]))

# ---------------------------------------------------------------- 首页与存档
def update_index(d):
    f = P("index.html"); s = open(f, encoding="utf-8").read(); m = d["meta"]; ym = m["date"][:7]; y, mo = ym.split("-"); href = f'archive/{ym}/{m["date"]}.html'
    a, z = "<!-- TECH_LATEST_START -->", "<!-- TECH_LATEST_END -->"
    card = f'''{a}
  <a class="latest-card tech" href="{href}">
    <span class="label">最新一期</span>
    <h2>{esc(d["headline"])}</h2>
    <div class="sub">{esc(" · ".join(t["short"] for t in d["top"][:3]))}</div>
    <div class="sub">科技早报 {m["date"]} · 第 {m["issue"]} 期 · {esc(m["card"])}</div>
    <div class="cta">阅读全文 →</div>
  </a>
  '''
    s = s[:s.index(a)] + card + s[s.index(z):]
    a, z = s.index("<!-- TECH_ARCHIVE_START -->"), s.index("<!-- TECH_ARCHIVE_END -->"); arc = s[a:z]
    li = f'        <li><a href="{href}"><span>{m["date"]} · 科技早报</span><span class="issue-no">第{m["issue"]}期</span></a></li>\n'
    if href not in arc:
        head = f"<summary>{y}年{int(mo)}月 "
        if head in arc:
            i = arc.index(head); j = arc.index('<ul class="day-list">\n', i) + len('<ul class="day-list">\n'); arc = arc[:j] + li + arc[j:]
        else:
            arc = arc.replace('<details class="month-group" open>', '<details class="month-group">')
            i = arc.index('<section class="archive tech">') + len('<section class="archive tech">')
            arc = arc[:i] + f'\n    <details class="month-group" open>\n      {head}<span class="count">0 期</span></summary>\n      <ul class="day-list">\n{li}      </ul>\n    </details>' + arc[i:]
        def cnt(mm): return mm.group(1) + str(mm.group(0).count("<li>")) + " 期" + mm.group(3)
        arc = re.sub(r'(<span class="count">)(\d+) 期(</span></summary>.*?</ul>)', cnt, arc, flags=re.S)
    open(f, "w", encoding="utf-8").write(s[:a] + arc + s[z:])

def load(p, default):
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else default

def history(words):
    """在往期正文里查关键词，用来判断一条消息是不是旧闻。"""
    import glob
    for f in sorted(glob.glob(P("archive/2*/*.html")))[-20:]:
        t = html.unescape(re.sub(r"<[^>]+>", " ", open(f, encoding="utf-8").read().split("<body>", 1)[-1])); t = re.sub(r"\s+", " ", t)
        for w in words:
            for m in list(re.finditer(re.escape(w), t, re.I))[:2]: print(f"{os.path.basename(f)[:-5]}  [{w}]  …{t[max(0, m.start()-40):m.end()+80]}…")

def main():
    a = sys.argv[1:]
    if a and a[0] == "--history": return history(a[1:])
    src = a[0]; d = load(src, None); seen = load(P("data/seen.json"), {}); led = load(P("data/ledger.json"), [])
    E, W, st = check(d, seen)
    print("统计", json.dumps(st, ensure_ascii=False))
    for w in W: print("WARN", w)
    for e in E: print("FAIL", e)
    if E: sys.exit(f"共 {len(E)} 项未通过，未生成网页")
    if "--check" in a: return
    byid = {l["id"]: l for l in led}
    for l in d.get("ledger", []): byid[l["id"]] = {**byid.get(l["id"], {}), **l}
    merged = list(byid.values()); today = d["meta"]["date"]
    show = [l for l in merged if l["status"] == "open" or l.get("updated") == today]
    show.sort(key=lambda l: (l["status"] == "open", l["check_by"])); show = show[:10]
    out = a[a.index("--out") + 1] if "--out" in a else P("archive", today[:7], today + ".html")
    os.makedirs(os.path.dirname(out), exist_ok=True); open(out, "w", encoding="utf-8").write(page(d, show)); print("已生成", out)
    if "--publish" in a:
        update_index(d)
        for g in d["scan"]:
            for i in g["items"]: seen.setdefault(i["key"], {"date": today, "who": i["who"]})
        cut = (dt.date.fromisoformat(today) - dt.timedelta(days=60)).isoformat(); seen = {k: v for k, v in seen.items() if v["date"] >= cut}
        json.dump(seen, open(P("data/seen.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        json.dump(merged, open(P("data/ledger.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1); print("已更新首页、台账、查重库")
    if "--pdf" in a:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(); pg = b.new_page(); pg.goto("file://" + os.path.abspath(out), wait_until="load"); pg.wait_for_timeout(600)
            pg.pdf(path=a[a.index("--pdf") + 1], format="A4", print_background=True, prefer_css_page_size=True); b.close()
        print("已导出 PDF")

if __name__ == "__main__": main()
