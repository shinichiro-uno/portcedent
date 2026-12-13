# SPDX-License-Identifier: Apache-2.0
"""Self-contained HTML report of a scan.

One file, no external assets, no network access: the styles and the small
script are inline.  Everything is rendered here in Python and readable with
scripting off; the script only adds filtering, a theme switch and tooltips.

All text that comes from the scanned tree or from the index is escaped, and a
link is only emitted when its target starts with ``https://``.
"""
from __future__ import annotations

import html
import re
import time

from . import __version__
from .constructs import KIND_LABELS
from .evidence import KIND_PHRASES
from .report import DISCLAIMER, TAGLINE
from .scan import GAP_CAVEAT

MAX_BARS = 24
MAX_PRECEDENTS = 6
MAX_OCCURRENCES = 12

TIER_LABEL = {"A": "Precedent", "B": "Reference gap + precedent", "C": "Reference gap",
              None: "Below the thresholds"}
TIER_SHORT = {"A": "Precedent", "B": "Gap + precedent", "C": "Reference gap", None: "Below thresholds"}
TIER_CLASS = {"A": "a", "B": "b", "C": "c", None: "w"}

_LIGHT = {
    "plane": "#f9f9f9", "surface": "#ffffff", "ink": "#191919", "ink2": "#666666",
    "grid": "#e7e7e7", "base": "#c2c2c2", "border": "rgba(11,11,11,.10)", "code": "#f3f3f3",
    "a": "#257de0", "b": "#f47230", "c": "#00b894", "w": "#a3a3a3",
    "meter": "#666666", "track": "#e7e7e7", "tip": "#191919", "tipink": "#ffffff",
}
_DARK = {
    "plane": "#0b0b0b", "surface": "#191919", "ink": "#efefef", "ink2": "#9c9c9c",
    "grid": "#303030", "base": "#474747", "border": "rgba(255,255,255,.10)", "code": "#232323",
    "a": "#338ced", "b": "#e76624", "c": "#00a888", "w": "#6b6b6b",
    "meter": "#9c9c9c", "track": "#303030", "tip": "#efefef", "tipink": "#191919",
}


def _vars(palette):
    return "".join("--%s:%s;" % (k, v) for k, v in palette.items())


CSS = """
:root{%(light)scolor-scheme:light}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])){%(dark)scolor-scheme:dark}}
:root[data-theme="dark"]{%(dark)scolor-scheme:dark}
*{box-sizing:border-box}
[hidden]{display:none!important}
html{-webkit-text-size-adjust:100%%}
body{margin:0;background:var(--plane);color:var(--ink);
 font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
code,pre,.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace}
a{color:inherit;text-decoration:underline;text-decoration-color:var(--base);text-underline-offset:2px}
a:hover{text-decoration-color:currentColor}
h1,h2,h3,h4,p{margin:0}
.wrap{max-width:1180px;margin:0 auto;padding:0 24px}
.top{border-bottom:1px solid var(--border);background:var(--surface)}
.top .wrap{display:flex;align-items:center;gap:16px;min-height:56px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:10px;font-weight:650;font-size:17px;letter-spacing:-.01em}
.dots{display:inline-flex;gap:3px}
.dots i{width:9px;height:9px;border-radius:50%%;display:block}
.dots i:nth-child(1){background:var(--a)}.dots i:nth-child(2){background:var(--b)}.dots i:nth-child(3){background:var(--c)}
.tagline{color:var(--ink2);font-weight:400;font-size:14px}
.top .right{margin-left:auto;display:flex;align-items:center;gap:14px;color:var(--ink2);font-size:13px}
button,select,input{font:inherit;color:inherit}
.btn{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:5px 11px;cursor:pointer;font-size:13px}
.btn:hover{border-color:var(--base)}
main{padding:28px 0 8px}
.hero{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:24px;align-items:stretch;margin-bottom:24px}
.hero-main{padding:6px 0}
.eyebrow{color:var(--ink2);font-size:13px;margin-bottom:6px}
.hero-num{font-size:76px;line-height:1;font-weight:650;letter-spacing:-.03em}
.hero-label{font-size:19px;line-height:1.35;margin-top:10px;max-width:24em}
.hero-sub{color:var(--ink2);margin-top:10px;font-size:14px;max-width:34em}
.tiles{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;align-content:center}
.tile{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:14px 16px 16px;
 display:flex;flex-direction:column;gap:6px;text-decoration:none}
a.tile:hover{border-color:var(--base)}
.tile .value{font-size:34px;line-height:1.1;font-weight:650;letter-spacing:-.02em}
.tile .unit{font-size:14px;font-weight:400;color:var(--ink2);letter-spacing:0}
.tile .desc{color:var(--ink2);font-size:13px;line-height:1.4}
.pill{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;font-weight:600;white-space:nowrap}
.tile .pill{white-space:normal}
.sw{width:10px;height:10px;border-radius:3px;display:inline-block;flex:none;background:var(--w)}
.sw.a{background:var(--a)}.sw.b{background:var(--b)}.sw.c{background:var(--c)}
.letter{display:inline-block;min-width:1.5em;text-align:center;border:1px solid var(--border);border-radius:5px;
 padding:0 4px;font-size:12px;font-weight:650;line-height:1.5}
.strip{display:flex;flex-wrap:wrap;gap:8px 22px;color:var(--ink2);font-size:13px;margin:-8px 0 22px}
.strip b{color:var(--ink);font-weight:600}
.panel{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:20px 22px;margin-bottom:24px}
.panel h2,.section-head h2{font-size:17px;font-weight:650;letter-spacing:-.01em}
.panel .sub{color:var(--ink2);font-size:13.5px;margin-top:2px}
.legend{display:flex;gap:18px;flex-wrap:wrap;margin:12px 0 6px;font-size:13px;color:var(--ink2)}
.legend span{display:inline-flex;align-items:center;gap:6px}
.chart{margin-top:8px;position:relative}
.bars{position:relative;padding-bottom:22px}
.grid{position:absolute;left:var(--labelw);right:56px;top:0;bottom:22px;pointer-events:none}
.grid i{position:absolute;top:0;bottom:0;width:1px;background:var(--grid)}
.grid i:first-child{background:var(--base)}
.grid b{position:absolute;bottom:-20px;transform:translateX(-50%%);font-weight:400;font-size:11.5px;color:var(--ink2);
 font-variant-numeric:tabular-nums}
.bar-row{--labelw:220px;display:grid;grid-template-columns:220px minmax(0,1fr);align-items:center;height:24px;
 text-decoration:none;position:relative;border-radius:4px}
.bars{--labelw:220px}
.bar-row:hover,.bar-row:focus-visible{background:var(--plane);outline:none}
.bar-row .label{font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-right:12px;text-align:right}
.bar-row .track{display:flex;align-items:center;gap:7px;padding-right:56px;min-width:0}
.bar{height:14px;border-radius:0 4px 4px 0;min-width:2px;background:var(--w)}
.bar.a{background:var(--a)}.bar.b{background:var(--b)}.bar.c{background:var(--c)}
.bar-row .val{font-size:12px;font-variant-numeric:tabular-nums;color:var(--ink)}
.axis-title{font-size:12px;color:var(--ink2);padding-left:var(--labelw);margin-top:2px}
details.table{margin-top:14px}
details>summary{cursor:pointer;color:var(--ink2);font-size:13px}
table{border-collapse:collapse;width:100%%;font-size:13.5px;margin-top:10px}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--grid);vertical-align:top}
th{font-weight:600;font-size:12.5px;color:var(--ink2);border-bottom-color:var(--base)}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
tr.zero td{color:var(--ink2)}
.filters{position:sticky;top:0;z-index:5;background:var(--plane);padding:10px 0;margin-bottom:6px;
 display:flex;gap:10px;align-items:center;flex-wrap:wrap;border-bottom:1px solid transparent}
.filters input[type=search]{flex:1 1 150px;max-width:300px;background:var(--surface);border:1px solid var(--border);
 border-radius:8px;padding:7px 11px;font-size:14px}
.filters select{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:7px 9px;font-size:13.5px}
.chip{display:inline-flex;align-items:center;gap:6px;background:var(--surface);border:1px solid var(--border);
 border-radius:999px;padding:5px 12px;font-size:13px;cursor:pointer}
.chip[aria-pressed=true]{border-color:var(--ink);box-shadow:inset 0 0 0 1px var(--ink)}
.chip .cnt{color:var(--ink2);font-variant-numeric:tabular-nums}
.shown{margin-left:auto;color:var(--ink2);font-size:13px;white-space:nowrap}
.section-head{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap;margin:22px 0 12px}
.section-head .what{color:var(--ink2);font-size:13.5px}
.section-head .count{margin-left:auto;color:var(--ink2);font-size:13px}
.card{background:var(--surface);border:1px solid var(--border);border-left:3px solid var(--w);border-radius:10px;
 padding:16px 20px 16px 18px;margin-bottom:12px}
.card,.tier-section,.panel,details.weak{scroll-margin-top:var(--barh,104px)}
.card.a{border-left-color:var(--a)}.card.b{border-left-color:var(--b)}.card.c{border-left-color:var(--c)}
.card:target{box-shadow:0 0 0 2px var(--ink)}
.card-head{display:flex;align-items:center;gap:10px 14px;flex-wrap:wrap}
.card-head .name{font-size:17px;font-weight:650;word-break:break-word}
.card-head .kind{color:var(--ink2);font-size:13px}
.card-head .metric{margin-left:auto;display:flex;align-items:center;gap:10px;font-size:13.5px;white-space:nowrap}
.metric b{font-weight:650}
.meter{width:84px;height:6px;border-radius:3px;background:var(--track);overflow:hidden;display:inline-block}
.meter i{display:block;height:100%%;background:var(--meter);border-radius:3px}
.pct{font-variant-numeric:tabular-nums;color:var(--ink2);min-width:2.6em;text-align:right}
.msg{margin-top:8px;max-width:78ch}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px;align-items:center}
.chips .lead{font-size:12.5px;color:var(--ink2);margin-right:2px}
.tag{font-size:12.5px;border:1px solid var(--border);border-radius:999px;padding:2px 9px;color:var(--ink)}
.tag b{font-weight:650;margin-left:5px;font-variant-numeric:tabular-nums}
.tag code{font-size:12px}
.cols{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:8px 28px;margin-top:14px}
.cols h4{font-size:12.5px;font-weight:600;color:var(--ink2);margin-bottom:6px}
ul.list{list-style:none;margin:0;padding:0}
ul.list li{padding:5px 0;border-top:1px solid var(--grid)}
ul.list li:first-child{border-top:0}
.loc{font-size:12.5px;color:var(--ink2)}
pre.src{margin:3px 0 0;background:var(--code);border-radius:6px;padding:6px 9px;font-size:12.5px;line-height:1.45;
 overflow-x:auto;white-space:pre}
.prec a{font-size:13.5px;word-break:break-word}
.prec a b{font-weight:650}
.prec .path{font-size:12.5px}
.meta{font-size:12.5px;color:var(--ink2)}
.more{font-size:12.5px;color:var(--ink2);padding-top:5px}
.refs{margin-top:12px;font-size:13px;color:var(--ink2);display:flex;gap:6px 20px;flex-wrap:wrap}
details.weak{margin:22px 0 24px}
details.weak>summary{font-size:15px;color:var(--ink);font-weight:600;padding:8px 0}
details.weak>p{color:var(--ink2);font-size:13.5px;margin:2px 0 14px;max-width:80ch}
.method ul{margin:10px 0 0;padding-left:18px}
.method li{margin:5px 0;max-width:92ch}
.method .pill{margin-right:4px}
.none{padding:28px;text-align:center;color:var(--ink2)}
footer.foot{color:var(--ink2);font-size:12.5px;padding:8px 0 36px}
#tip{position:fixed;z-index:20;pointer-events:none;background:var(--tip);color:var(--tipink);font-size:12.5px;
 line-height:1.4;padding:7px 10px;border-radius:7px;max-width:320px;box-shadow:0 4px 14px rgba(0,0,0,.18)}
#tip b{font-weight:650}
@media (max-width:900px){.hero{grid-template-columns:1fr}.cols{grid-template-columns:1fr}
 .bar-row{grid-template-columns:140px minmax(0,1fr)}.bars{--labelw:140px}.bar-row{--labelw:140px}}
@media (max-width:560px){.tiles{grid-template-columns:1fr}.hero-num{font-size:60px}}
@media print{.filters,.btn,#tip{display:none!important}body{background:#fff}.card,.panel{break-inside:avoid}}
""" % {"light": _vars(_LIGHT), "dark": _vars(_DARK)}

JS = r"""
(function(){
var doc=document,root=doc.documentElement;
function $(s,e){return (e||doc).querySelector(s)}
function $$(s,e){return [].slice.call((e||doc).querySelectorAll(s))}
var cards=$$('.card'),state={tier:'all',kind:'all',q:''};
var search=$('#q'),kindSel=$('#kind'),shown=$('#shown'),weak=$('#weak'),bar=$('.filters');
/* the filter bar stays on screen; a jump to a card must end below it, however many rows it takes */
function barHeight(){if(bar)root.style.setProperty('--barh',(bar.offsetHeight+12)+'px')}
window.addEventListener('resize',barHeight);
function apply(){
  var n=0,total=0,q=state.q.toLowerCase();
  cards.forEach(function(c){
    var inWeak=c.getAttribute('data-tier')==='W';
    var ok=(state.tier==='all'||c.getAttribute('data-tier')===state.tier)&&
           (state.kind==='all'||c.getAttribute('data-kind')===state.kind)&&
           (!q||c.getAttribute('data-search').indexOf(q)>=0);
    c.hidden=!ok;
    if(!inWeak){total++;if(ok)n++;}
  });
  $$('.tier-section').forEach(function(s){
    var all=$$('.card',s),vis=all.filter(function(c){return !c.hidden}).length,cnt=$('.count',s);
    s.hidden=!vis;
    if(cnt){if(!cnt.getAttribute('data-all'))cnt.setAttribute('data-all',cnt.textContent);
      cnt.textContent=vis===all.length?cnt.getAttribute('data-all'):vis+' of '+all.length+' constructs shown';}
  });
  if(weak){weak.hidden=state.tier!=='all'&&state.tier!=='W';if(state.tier==='W')weak.open=true;}
  var none=$('#none');if(none)none.hidden=n>0||state.tier==='W';
  if(shown){shown.textContent=n+' of '+total+' constructs';shown.hidden=(n===total)||state.tier==='W';}
  $$('.chip').forEach(function(b){b.setAttribute('aria-pressed',b.getAttribute('data-tier')===state.tier?'true':'false')});
  barHeight();
}
$$('.chip').forEach(function(b){b.addEventListener('click',function(){state.tier=b.getAttribute('data-tier');apply()})});
if(search)search.addEventListener('input',function(){state.q=search.value;apply()});
if(kindSel)kindSel.addEventListener('change',function(){state.kind=kindSel.value;apply()});
var themeBtn=$('#theme');
function isDark(){var t=root.getAttribute('data-theme');
  return t?t==='dark':(window.matchMedia&&matchMedia('(prefers-color-scheme: dark)').matches)}
function setTheme(t){root.setAttribute('data-theme',t);if(themeBtn)themeBtn.textContent=t==='dark'?'Light theme':'Dark theme'}
if(themeBtn){themeBtn.hidden=false;themeBtn.textContent=isDark()?'Light theme':'Dark theme';
  themeBtn.addEventListener('click',function(){setTheme(isDark()?'light':'dark')})}
/* state from the address: #theme=dark&tier=A&kind=inc&q=epoll&at=c-id-madvise&weak=1 */
var h=location.hash.replace(/^#/,''),at=null;
if(h.indexOf('=')>=0){h.split('&').forEach(function(p){var kv=p.split('='),k=kv[0],v=decodeURIComponent(kv[1]||'');
  if(k==='theme'&&(v==='dark'||v==='light'))setTheme(v);
  else if(k==='tier')state.tier=v;
  else if(k==='kind'){state.kind=v;if(kindSel)kindSel.value=v}
  else if(k==='q'){state.q=v;if(search)search.value=v}
  else if(k==='weak'&&weak)weak.open=true;
  else if(k==='at')at=v;});}
apply();
if(at){var el=doc.getElementById(at);if(el){var d=el.closest('details');if(d)d.open=true;el.scrollIntoView();}}
/* tooltips on the bars */
var tip=$('#tip');
function place(x,y){var w=tip.offsetWidth,hh=tip.offsetHeight,vw=window.innerWidth,vh=window.innerHeight;
  var l=Math.min(x+14,vw-w-8),t=y+16;if(t+hh>vh-8)t=y-hh-12;tip.style.left=Math.max(8,l)+'px';tip.style.top=Math.max(8,t)+'px'}
$$('.bar-row').forEach(function(r){
  function fill(){tip.innerHTML='';var b=doc.createElement('b');b.textContent=r.getAttribute('data-name');
    tip.appendChild(b);tip.appendChild(doc.createElement('br'));
    tip.appendChild(doc.createTextNode(r.getAttribute('data-tip')));tip.hidden=false}
  r.addEventListener('mouseenter',function(e){fill();place(e.clientX,e.clientY)});
  r.addEventListener('mousemove',function(e){place(e.clientX,e.clientY)});
  r.addEventListener('mouseleave',function(){tip.hidden=true});
  r.addEventListener('focus',function(){fill();var b=r.getBoundingClientRect();place(b.left+b.width/2,b.bottom-8)});
  r.addEventListener('blur',function(){tip.hidden=true});
  r.removeAttribute('title');
});
})();
"""


def e(text):
    return html.escape("" if text is None else str(text), quote=True)


def _plural(n, word):
    if n == 1:
        return "1 " + word
    return "%d %s%s" % (n, word, "es" if word.endswith(("ch", "sh", "s", "x")) else "s")


def _safe_url(url):
    return url if isinstance(url, str) and url.startswith("https://") else None


def _link(url, inner_html):
    url = _safe_url(url)
    if not url:
        return inner_html
    return '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (e(url), inner_html)


def _slug(text):
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-") or "x"


def _pill(tier, with_label=True, short=False):
    cls = TIER_CLASS[tier]
    letter = tier or "–"
    label = " %s" % e((TIER_SHORT if short else TIER_LABEL)[tier]) if with_label else ""
    return '<span class="pill"><i class="sw %s"></i><span class="letter">%s</span>%s</span>' % (cls, e(letter), label)


def _ticks(maximum):
    """Axis ticks for a bar chart that starts at zero: ``(top, [values])``."""
    maximum = max(1, int(maximum))
    for step in (1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000):
        if maximum / float(step) <= 6:
            break
    top = ((maximum + step - 1) // step) * step
    return top, list(range(0, top + 1, step))


def _line_range(lines):
    a, b = lines
    return "L%d" % a if a == b else "L%d–%d" % (a, b)


# ----------------------------------------------------------------------
def _card(con, card_id):
    cls = TIER_CLASS[con.tier]
    kind = KIND_LABELS.get(con.kind, con.kind)
    files = sorted(set(o[0] for o in con.occurrences))
    search = " ".join([con.display, con.name, kind] + files + con.projects).lower()
    out = ['<article class="card %s" id="%s" data-tier="%s" data-kind="%s" data-search="%s">' % (
        cls, e(card_id), con.tier or "W", e(con.kind), e(search))]
    # header
    out.append('<div class="card-head">%s<code class="name">%s</code><span class="kind">%s</span>' % (
        _pill(con.tier, False), e(con.display), e(kind)))
    if con.ports:
        pct = int(round(con.confidence * 100))
        out.append('<span class="metric"><span><b>%d</b> %s</span>'
                   '<span class="meter" role="img" aria-label="confidence %d%%"><i style="width:%d%%"></i></span>'
                   '<span class="pct" title="Confidence: of the places where a port\'s change shows this construct, '
                   'the share where the construct itself was changed (averaged over ports).">%d%%</span></span>' % (
                       con.ports, "port" if con.ports == 1 else "ports", pct, pct, pct))
    else:
        out.append('<span class="metric"><span class="meta">no precedent in the index</span></span>')
    out.append('</div>')
    out.append('<p class="msg">%s</p>' % e(con.describe(brief=True)))
    if con.changes:
        out.append('<div class="chips"><span class="lead">What the ports did</span>')
        for change, n in con.changes:
            out.append('<span class="tag">%s<b>%d</b></span>' % (e(KIND_PHRASES.get(change, change)), n))
        out.append('</div>')
    if con.alternatives:
        out.append('<div class="chips"><span class="lead">Seen in its place</span>')
        for alt, n in con.alternatives:
            out.append('<span class="tag"><code>%s</code><b>%d</b></span>' % (e(alt), n))
        out.append('</div>')
    if con.gap and con.kind == "inc" and con.gap_functions:
        out.append('<div class="chips"><span class="lead">Declares (per Linux man-pages)</span>')
        for fn in con.gap_functions:
            out.append('<span class="tag"><code>%s</code></span>' % e(fn))
        out.append('</div>')
    # two columns: the user's code, the precedents
    out.append('<div class="cols"><div><h4>In this tree (%s)</h4><ul class="list">' % _plural(len(con.occurrences), "place"))
    for f, line, _col, text in con.occurrences[:MAX_OCCURRENCES]:
        out.append('<li><span class="loc mono">%s:%d</span><pre class="src">%s</pre></li>' % (e(f), line, e(text)))
    out.append('</ul>')
    if len(con.occurrences) > MAX_OCCURRENCES:
        out.append('<div class="more">+ %d more</div>' % (len(con.occurrences) - MAX_OCCURRENCES))
    out.append('</div><div>')
    links = con.precedents or con.qnx_side
    if con.precedents:
        out.append('<h4>Precedents in published QNX ports (%d of %s)</h4><ul class="list prec">' % (
            min(len(con.precedents), MAX_PRECEDENTS), _plural(con.ports, "port")))
    elif con.qnx_side:
        out.append('<h4>QNX-only code that uses it</h4><ul class="list prec">')
    else:
        out.append('<h4>Precedents</h4><p class="meta">None in the index. This finding rests on the two '
                   'public name lists only.</p>')
    for p in links[:MAX_PRECEDENTS]:
        inner = '<b>%s</b> <span class="path mono">%s</span>' % (e(p["project"] or "?"), e(p["path"]))
        meta = [_line_range(p["lines"]), p["change_phrase"]]
        if p.get("license"):
            meta.append("upstream licence %s" % p["license"])
        meta.append("%s %s" % ("patch in" if p["via"] == "patch" else "fork", p["source"]))
        out.append('<li>%s<div class="meta">%s</div></li>' % (
            _link(p["url"], inner), " · ".join(e(m) for m in meta)))
    if links:
        out.append('</ul>')
    shown_projects = set(p["project"] for p in con.precedents[:MAX_PRECEDENTS])
    rest = [p for p in con.projects if p not in shown_projects]
    if con.precedents and con.ports > len(shown_projects) and rest:
        out.append('<div class="more">Also changed in: %s</div>' % e(", ".join(rest[:14]) + (
            " and %d more" % (len(rest) - 14) if len(rest) > 14 else "")))
    out.append('</div></div>')
    refs = []
    if con.qnx_doc:
        label = "QNX 8.0 C Library Reference: %s" % con.name
        if con.qnx_doc_kind != "libref":
            label = "QNX 8.0 documentation (listed as described elsewhere): %s" % con.name
        refs.append(_link(con.qnx_doc, e(label)))
    if con.linux_man:
        refs.append(_link(con.linux_man, e("Linux man page: %s" % con.name)))
    if refs:
        out.append('<div class="refs">%s</div>' % "".join("<span>%s</span>" % r for r in refs))
    out.append('</article>')
    return "".join(out)


def _chart(result, ids):
    cons = [c for c in result.reported() if c.ports][:MAX_BARS]
    if not cons:
        return ""
    cons.sort(key=lambda c: (-c.ports, -c.confidence, c.name))
    top, ticks = _ticks(max(c.ports for c in cons))
    out = ['<section class="panel" id="chart"><h2>Constructs in this tree, by how many QNX ports changed them</h2>'
           '<p class="sub">Each bar is one construct found here. Its length is the number of independent '
           'ported projects whose QNX changes touched that construct. Select a bar to jump to its precedents.</p>']
    tiers = [t for t in ("A", "B") if any(c.tier == t for c in cons)]
    if len(tiers) > 1:
        out.append('<div class="legend">%s</div>' % "".join(
            '<span><i class="sw %s"></i>%s · %s</span>' % (TIER_CLASS[t], t, e(TIER_LABEL[t])) for t in tiers))
    out.append('<div class="chart"><div class="bars"><div class="grid">')
    for t in ticks:
        out.append('<i style="left:%.3f%%"></i><b style="left:%.3f%%">%d</b>' % (
            100.0 * t / top, 100.0 * t / top, t))
    out.append('</div>')
    for c in cons:
        tip = "%s changed it · confidence %d%% · %s here · %s" % (
            _plural(c.ports, "port"), round(c.confidence * 100), _plural(len(c.occurrences), "place"),
            TIER_LABEL[c.tier])
        out.append('<a class="bar-row" href="#%s" data-name="%s" data-tip="%s" title="%s">'
                   '<span class="label mono">%s</span><span class="track">'
                   '<span class="bar %s" style="width:%.3f%%"></span><span class="val">%d</span></span></a>' % (
                       e(ids[c.key]), e(c.display), e(tip), e("%s: %s" % (c.display, tip)), e(c.display),
                       TIER_CLASS[c.tier], 100.0 * c.ports / top, c.ports))
    out.append('</div><div class="axis-title">Independent QNX ports that changed the construct</div></div>')
    hidden = len([c for c in result.reported() if c.ports]) - len(cons)
    if hidden > 0:
        out.append('<p class="sub">%d more below.</p>' % hidden)
    # the same data as a table
    out.append('<details class="table"><summary>Show as a table</summary><table><thead><tr><th>Construct</th>'
               '<th>Kind</th><th>Tier</th><th class="n">Ports</th><th class="n">Confidence</th>'
               '<th class="n">Places here</th></tr></thead><tbody>')
    for c in result.reported():
        out.append('<tr><td><a href="#%s"><code>%s</code></a></td><td>%s</td><td>%s</td><td class="n">%s</td>'
                   '<td class="n">%s</td><td class="n">%d</td></tr>' % (
                       e(ids[c.key]), e(c.display), e(KIND_LABELS.get(c.kind, c.kind)), _pill(c.tier),
                       c.ports if c.ports else "–",
                       "%d%%" % round(c.confidence * 100) if c.ports else "–", len(c.occurrences)))
    out.append('</tbody></table></details></section>')
    return "".join(out)


def _files_table(result):
    per = {}
    for c in result.reported():
        for f, _l, _c, _t in c.occurrences:
            per.setdefault(f, {"A": 0, "B": 0, "C": 0})[c.tier] += 1
    rows = sorted(result.files, key=lambda f: (-sum(per.get(f["path"], {}).values()), f["path"]))
    out = ['<section class="panel" id="files"><h2>By file</h2><p class="sub">Places to look in each scanned file, by tier.</p>'
           '<table><thead><tr><th>File</th><th>Type</th><th class="n">Lines</th>'
           '<th class="n">A</th><th class="n">B</th><th class="n">C</th><th class="n">Total</th></tr></thead><tbody>']
    for f in rows[:400]:
        t = per.get(f["path"], {"A": 0, "B": 0, "C": 0})
        total = t["A"] + t["B"] + t["C"]
        out.append('<tr%s><td class="mono">%s</td><td>%s</td><td class="n">%d</td><td class="n">%s</td>'
                   '<td class="n">%s</td><td class="n">%s</td><td class="n">%d</td></tr>' % (
                       "" if total else ' class="zero"', e(f["path"]),
                       "C/C++" if f["kind"] == "c" else "build", f["lines"],
                       t["A"] or "–", t["B"] or "–", t["C"] or "–", total))
    out.append('</tbody></table>')
    if len(rows) > 400:
        out.append('<p class="sub">%d more files without findings are not listed.</p>' % (len(rows) - 400))
    if result.skipped:
        out.append('<p class="sub">Skipped: %s.</p>' % e(", ".join(
            "%s (%s)" % (s["path"], s["reason"]) for s in result.skipped[:20])))
    out.append('</section>')
    return "".join(out)


def _method(result):
    opt = result.options
    data = result.index_info.get("data") or {}
    bf = data.get("build_files") or {}
    ev = data.get("evaluation")
    out = ['<section class="panel method" id="method"><h2>How to read this report</h2><ul>']
    out.append('<li>%s At least %d independent QNX ports changed the construct, and it was the thing changed in '
               'at least %d%% of the places where their changes show it.</li>' % (
                   _pill("A"), opt.min_ports, round(opt.min_confidence * 100)))
    out.append('<li>%s The name is in the Linux man-pages, has no entry in the QNX 8.0 C Library Reference '
               'index, and at least one port changed it.</li>' % _pill("B"))
    out.append('<li>%s The name is in the Linux man-pages and has no entry in the QNX 8.0 C Library Reference '
               'index. No port in the index changed it. %s</li>' % (_pill("C"), e(GAP_CAVEAT)))
    out.append('<li><b>Ports</b> are projects, not patches: a change is counted once per project, even when it '
               'is present in several patches or branches or in a vendored copy of another project.</li>')
    out.append('<li><b>Confidence</b> is, per port, the share of the places where its changes show the construct '
               'in which the construct itself was changed; the figure is the average over ports.</li>')
    out.append('<li><b>The index</b> was mined from %s patch files in %s and from %s comparisons between forks '
               'in github.com/qnx-ports and their upstream projects: %s projects, %s distinct changes. It holds '
               'metadata and links only; no source text of those projects is stored.</li>' % (
                   e(data.get("patch_files", "?")),
                   _link("https://github.com/%s/tree/%s" % (bf.get("repo"), bf.get("sha")),
                         e("%s@%s" % (bf.get("repo"), (bf.get("sha") or "")[:10]))) if bf.get("sha") else "qnx-ports/build-files",
                   e(data.get("fork_comparisons", "?")), e(result.index_info.get("projects", "?")),
                   e(data.get("hunks_distinct", "?"))))
    if ev and ev.get("min_ports") == opt.min_ports and abs(ev.get("min_confidence", -1) - opt.min_confidence) < 1e-9:
        out.append('<li><b>Measured</b> with each project held out in turn, at these settings: %.1f%% of the lines '
                   'a port changed are flagged and %.1f%% of the nearby lines it left alone (%d changed lines in %d '
                   'projects). Most of a port is specific to its project; this report covers the part that repeats. '
                   'Run <code>portcedent eval</code> for the full table.</li>' % (
                       100 * ev["recall_any"], 100 * ev["flag_rate"], ev["changed_lines"], ev["projects"]))
    out.append('<li><b>Limits.</b> A finding points at precedents; it is not a verdict. The scan reads source text '
               'only: nothing was compiled, and nothing was run on QNX to produce this report.</li>')
    out.append('</ul></section>')
    return "".join(out)


def render_html(result, title=None, now=None):
    s = result.summary()
    opt = result.options
    reported = result.reported()
    weak = [c for c in result.constructs if c.tier is None]
    ids, used = {}, set()
    for c in result.constructs:
        base = "c-%s-%s" % (c.kind, _slug(c.name))
        cid, n = base, 2
        while cid in used:
            cid = "%s-%d" % (base, n)
            n += 1
        used.add(cid)
        ids[c.key] = cid
    title = title or "portcedent report: %s" % result.shown_root
    stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(now))
    by_tier, con_tier = s["findings_by_tier"], s["constructs_by_tier"]
    out = ['<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
           '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
           '<meta name="generator" content="portcedent %s">\n<title>%s</title>\n<style>%s</style>\n</head>\n<body>\n' % (
               e(__version__), e(title), CSS)]
    out.append('<header class="top"><div class="wrap"><div class="brand"><span class="dots" aria-hidden="true">'
               '<i></i><i></i><i></i></span>portcedent<span class="tagline">%s</span></div>'
               '<div class="right"><span>%s</span><button class="btn" id="theme" type="button" hidden>Dark theme</button>'
               '</div></div></header>\n' % (e(TAGLINE), e(DISCLAIMER[0].upper() + DISCLAIMER[1:])))
    out.append('<main><div class="wrap">\n')
    # hero
    out.append('<section class="hero"><div class="hero-main"><div class="eyebrow">Scan of <code>%s</code></div>'
               '<div class="hero-num">%d</div><div class="hero-label">%s to check before this code is built for '
               'QNX 8.0</div><p class="hero-sub">%s in %d of %s. Every finding links to the lines where a published '
               'QNX port changed the same construct, or to the reference page that is missing.</p></div>' % (
                   e(result.shown_root), s["findings"], "place" if s["findings"] == 1 else "places",
                   _plural(s["constructs"], "distinct construct"), s["files_with_findings"],
                   _plural(s["files_scanned"], "scanned file")))
    tile_desc = {
        "A": "changed by at least %d independent QNX ports" % opt.min_ports,
        "B": "not in the QNX 8.0 library index, and changed by a port",
        "C": "not in the QNX 8.0 library index; no port changed it",
    }
    out.append('<div class="tiles">')
    for tier in ("A", "B", "C"):
        out.append('<a class="tile" href="#tier-%s">%s<span class="value">%d <span class="unit">%s</span></span>'
                   '<span class="desc">%s · %s</span></a>' % (
                       tier.lower(), _pill(tier), con_tier[tier], "construct" if con_tier[tier] == 1 else "constructs",
                       _plural(by_tier[tier], "place"), e(tile_desc[tier])))
    out.append('</div></section>\n')
    # strip of secondary facts
    handled = s["already_handled"]
    strip = ['<span><b>%d</b> lines in <b>%d</b> C/C++ and <b>%d</b> build files</span>' % (
        s["lines"], s["c_files"], s["build_files"])]
    strip.append('<span><b>%d</b> warnings, <b>%d</b> notes</span>' % (s["warnings"], s["notes"]))
    not_reported = []
    if handled["qnx_aware_tests"]:
        not_reported.append("%s in #if chains that already name QNX" % _plural(handled["qnx_aware_tests"], "test"))
    if handled["excluded_for_qnx"]:
        not_reported.append("%s in code a QNX build skips" % _plural(handled["excluded_for_qnx"], "match"))
    if handled["qnx_only_lines"]:
        not_reported.append("%s of QNX-only code" % _plural(handled["qnx_only_lines"], "line"))
    if handled["defined_in_tree"]:
        not_reported.append("%s of names this tree defines itself" % _plural(handled["defined_in_tree"], "use"))
    if not_reported:
        strip.append('<span>Not reported: %s</span>' % e("; ".join(not_reported)))
    strip.append('<span>Settings: <code>--min-ports %d --min-confidence %.2f%s</code></span>' % (
        opt.min_ports, opt.min_confidence, "" if opt.reference_gap else " --no-gap"))
    out.append('<div class="strip">%s</div>\n' % "".join(strip))
    out.append(_chart(result, ids))
    # filters
    kinds = []
    for c in reported + weak:
        if c.kind not in kinds:
            kinds.append(c.kind)
    out.append('\n<div class="filters" role="group" aria-label="Filter the constructs">'
               '<input type="search" id="q" placeholder="Filter by name or file" aria-label="Filter by name, file or project">')
    out.append('<button class="chip" type="button" data-tier="all" aria-pressed="true">All<span class="cnt">%d</span></button>' % len(reported))
    for tier in ("A", "B", "C"):
        if con_tier[tier]:
            out.append('<button class="chip" type="button" data-tier="%s" aria-pressed="false">%s<span class="cnt">%d</span></button>' % (
                tier, _pill(tier, short=True), con_tier[tier]))
    if weak:
        out.append('<button class="chip" type="button" data-tier="W" aria-pressed="false">%s<span class="cnt">%d</span></button>' % (
            _pill(None, short=True), len(weak)))
    out.append('<select id="kind" aria-label="Kind of construct"><option value="all">All kinds</option>%s</select>' % "".join(
        '<option value="%s">%s</option>' % (e(k), e(KIND_LABELS.get(k, k))) for k in kinds))
    out.append('<span class="shown" id="shown" role="status" hidden></span></div>\n')
    # the constructs
    heads = {
        "A": "constructs that at least %d independent QNX ports changed" % opt.min_ports,
        "B": "in the Linux man-pages, not in the QNX 8.0 C Library Reference index, and changed by a port",
        "C": "in the Linux man-pages, not in the QNX 8.0 C Library Reference index",
    }
    if not reported:
        out.append('<div class="panel none">No findings. Nothing in this tree matches a construct that the indexed '
                   'QNX ports changed at these settings.</div>')
    for tier in ("A", "B", "C"):
        group = [c for c in reported if c.tier == tier]
        if not group:
            continue
        out.append('<section class="tier-section" id="tier-%s"><div class="section-head"><h2>%s</h2>'
                   '<span class="what">%s</span><span class="count">%s · %s</span></div>' % (
                       tier.lower(), _pill(tier), e(heads[tier]), _plural(len(group), "construct"),
                       _plural(sum(len(c.occurrences) for c in group), "place")))
        for c in group:
            out.append(_card(c, ids[c.key]))
            out.append("\n")
        out.append('</section>\n')
    out.append('<div class="panel none" id="none" hidden>No construct matches the filter.</div>')
    if weak:
        out.append('<details class="weak" id="weak"><summary>Below the thresholds: %s in %s</summary>'
                   '<p>Seen in port changes, but changed by fewer than %d ports or with a confidence under %d%%. '
                   'They are not counted above. They are listed because a weak precedent can still be the one '
                   'you need.</p>' % (_plural(len(weak), "construct"),
                                      _plural(sum(len(c.occurrences) for c in weak), "place"),
                                      opt.min_ports, round(opt.min_confidence * 100)))
        for c in weak:
            out.append(_card(c, ids[c.key]))
            out.append("\n")
        out.append('</details>\n')
    out.append(_files_table(result))
    out.append(_method(result))
    out.append('<footer class="foot">Generated %s by portcedent %s (%s). Index generated %s. '
               'QNX is a trademark of BlackBerry Limited; it is named here only to describe what the tool is for.'
               '</footer>\n' % (e(stamp), e(__version__), e(DISCLAIMER), e(result.index_info.get("generated") or "?")))
    out.append('</div></main>\n<div id="tip" role="tooltip" hidden></div>\n<script>%s</script>\n</body>\n</html>\n' % JS)
    return "".join(out)
