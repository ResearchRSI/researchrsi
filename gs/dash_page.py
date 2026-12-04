"""The dashboard page for `researchrsi dash`: one HTML document with inline CSS, JS and SVG (no network).

__DATA__ is the embedded view for a snapshot, or null for the live page, which polls /api/state.json.
"""

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root {
  --bg: #F5F0E6; --panel: #FBF8F2; --panel2: #F0E9DC; --ink: #1E1A17; --ink2: #4A423B; --muted: #7A7066;
  --rule: #E1D7C6; --accent: #4E2A84; --accent2: #B6ACD1; --accentbg: #ECE6F4;
  --brass: #8A5D12; --brassbg: #F3E6CC; --navy: #2D4B73; --navybg: #DFE7F1; --hunter: #2F5D3A; --hunterbg: #DDEBDD;
  --oxblood: #8E2332; --oxbloodbg: #F3DCDD; --shadow: 0 1px 2px rgba(60,40,20,.06), 0 4px 18px rgba(60,40,20,.05);
  --serif: "Source Serif 4", "Source Serif Pro", "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
  --sans: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  --mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
  color-scheme: light;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #16131A; --panel: #1F1B25; --panel2: #29232F; --ink: #EEE7DB; --ink2: #CFC5B8; --muted: #9D9387;
    --rule: #3A3342; --accent: #B9A3E3; --accent2: #6E5A99; --accentbg: #2E2640;
    --brass: #E0B25A; --brassbg: #3A2F1C; --navy: #93B4E0; --navybg: #1E2A3B; --hunter: #8CC79A; --hunterbg: #1D2E22;
    --oxblood: #EC8A96; --oxbloodbg: #3B1E24; --shadow: 0 1px 2px rgba(0,0,0,.3), 0 6px 22px rgba(0,0,0,.25);
    color-scheme: dark;
  }
}
:root[data-theme="dark"] {
  --bg: #16131A; --panel: #1F1B25; --panel2: #29232F; --ink: #EEE7DB; --ink2: #CFC5B8; --muted: #9D9387;
  --rule: #3A3342; --accent: #B9A3E3; --accent2: #6E5A99; --accentbg: #2E2640;
  --brass: #E0B25A; --brassbg: #3A2F1C; --navy: #93B4E0; --navybg: #1E2A3B; --hunter: #8CC79A; --hunterbg: #1D2E22;
  --oxblood: #EC8A96; --oxbloodbg: #3B1E24; --shadow: 0 1px 2px rgba(0,0,0,.3), 0 6px 22px rgba(0,0,0,.25);
  color-scheme: dark;
}
* { box-sizing: border-box; }
html, body { margin: 0; background: var(--bg); color: var(--ink); }
body { font: 14px/1.5 var(--sans); -webkit-font-smoothing: antialiased; }
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.wrap { max-width: 1280px; margin: 0 auto; padding: 28px 24px 64px; }
header.top { display: flex; gap: 24px; align-items: flex-start; justify-content: space-between; flex-wrap: wrap;
  padding-bottom: 20px; border-bottom: 1px solid var(--rule); margin-bottom: 22px; }
.brand { display: flex; gap: 14px; align-items: center; min-width: 0; }
.eyebrow { font-family: var(--sans); font-size: 11px; letter-spacing: .14em; text-transform: uppercase; color: var(--accent); font-weight: 600; margin-bottom: 2px; }
.seal { width: 44px; height: 44px; flex: none; }
h1 { font: 600 28px/1.15 var(--serif); margin: 0; letter-spacing: .1px; }
.problem { color: var(--ink2); margin-top: 4px; max-width: 760px; font-family: var(--serif); font-size: 15px; }
.facts { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; justify-content: flex-end; }
.fact { background: var(--panel); border: 1px solid var(--rule); border-radius: 10px; padding: 7px 12px; min-width: 92px; }
.fact .k { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: .08em; }
.fact .v { font-weight: 600; font-variant-numeric: tabular-nums; }
.budgetbar { height: 5px; background: var(--panel2); border-radius: 3px; margin-top: 5px; overflow: hidden; width: 120px; }
.budgetbar i { display: block; height: 100%; background: var(--accent); border-radius: 3px; }
.live { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--muted); }
.dot { width: 8px; height: 8px; border-radius: 50%; background: var(--hunter); display: inline-block; }
.dot.pulse { animation: pulse 1.8s ease-in-out infinite; }
.dot.off { background: var(--muted); }
@keyframes pulse { 0%,100% { opacity: 1; transform: scale(1); } 50% { opacity: .35; transform: scale(.8); } }
@media (prefers-reduced-motion: reduce) { .dot.pulse { animation: none; } }
button.theme { background: none; border: 1px solid var(--rule); color: var(--ink2); border-radius: 8px; padding: 5px 9px;
  font: inherit; font-size: 12px; cursor: pointer; }
section.panel { background: var(--panel); border: 1px solid var(--rule); border-radius: 14px; padding: 18px 20px 20px;
  box-shadow: var(--shadow); min-width: 0; }
h2 { font: 600 19px/1.25 var(--serif); margin: 0 0 4px; }
.sub { color: var(--muted); font-size: 12.5px; margin-bottom: 14px; }
.grid { display: grid; gap: 18px; margin-bottom: 18px; }
.g2 { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
.g3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.g64 { grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); }
@media (max-width: 900px) { .g2, .g3, .g64 { grid-template-columns: minmax(0, 1fr); } }
/* stage map */
.stages { display: flex; flex-wrap: wrap; gap: 8px 0; align-items: center; }
.stg { display: flex; align-items: center; }
.stg .pill { display: flex; align-items: center; gap: 7px; padding: 6px 11px 6px 8px; border-radius: 999px;
  border: 1px solid var(--rule); background: var(--panel); font-size: 13px; white-space: nowrap; color: var(--ink2); }
.stg .n { width: 20px; height: 20px; border-radius: 50%; display: inline-grid; place-items: center; font-size: 11px;
  font-weight: 600; background: var(--panel2); color: var(--muted); font-variant-numeric: tabular-nums; }
.stg.done .pill { color: var(--ink); }
.stg.done .n { background: var(--accent2); color: #fff; }
.stg.current .pill { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600;
  box-shadow: 0 0 0 4px var(--accentbg); }
:root[data-theme="dark"] .stg.current .pill { color: #16131A; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) .stg.current .pill { color: #16131A; } }
.stg.current .n { background: rgba(255,255,255,.22); color: inherit; }
.stg.finished .pill { background: var(--hunter); border-color: var(--hunter); color: var(--panel); font-weight: 600; }
.stg.stopped .pill { background: var(--oxblood); border-color: var(--oxblood); color: var(--panel); font-weight: 600; }
.stg.skipped .pill { opacity: .5; border-style: dashed; }
.stg.todo .pill { opacity: .72; }
.stg .link { width: 18px; height: 2px; background: var(--rule); }
.stg.done .link { background: var(--accent2); }
/* chips */
.chip { display: inline-flex; align-items: center; gap: 4px; font-size: 11.5px; font-weight: 600; padding: 1px 8px;
  border-radius: 999px; background: var(--panel2); color: var(--ink2); white-space: nowrap; line-height: 18px; }
.chip.good, .chip.pass, .chip.supported, .chip.accept, .chip.ok { background: var(--hunterbg); color: var(--hunter); }
.chip.bad, .chip.fail, .chip.refuted, .chip.stopped { background: var(--oxbloodbg); color: var(--oxblood); }
.chip.engineer, .chip.refine, .chip.open, .chip.inconclusive { background: var(--brassbg); color: var(--brass); }
.chip.testing, .chip.running, .chip.planned { background: var(--navybg); color: var(--navy); }
.chip.best, .chip.ours { background: var(--accent); color: #fff; }
.chip.soft { background: var(--accentbg); color: var(--accent); }
.chip.ghost { background: transparent; border: 1px solid var(--rule); color: var(--muted); font-weight: 500; }
/* activity */
.running { display: grid; gap: 10px; }
.run { display: flex; gap: 12px; align-items: center; padding: 10px 12px; border: 1px solid var(--rule); border-radius: 10px;
  background: var(--panel2); }
.run .who { font-weight: 600; }
.run .what { color: var(--ink2); font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.run .el { margin-left: auto; font-variant-numeric: tabular-nums; color: var(--muted); font-size: 12.5px; white-space: nowrap; }
.empty { color: var(--muted); font-style: italic; font-family: var(--serif); }
.tl { display: grid; grid-template-columns: minmax(90px, 150px) minmax(0, 1fr) 64px; gap: 5px 10px; align-items: center;
  font-size: 12.5px; }
.tl .nm { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink2); }
.tl .tr { position: relative; height: 12px; background: var(--panel2); border-radius: 6px; }
.tl .tr i { position: absolute; top: 0; height: 12px; border-radius: 6px; min-width: 4px; }
.tl .du { text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; }
.legend { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 12px; font-size: 12px; color: var(--muted); }
.legend span { display: inline-flex; align-items: center; gap: 5px; }
.legend i { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
/* ideas */
.tree { overflow-x: auto; }
.tree svg { display: block; margin: 0 auto; max-width: 100%; height: auto; }
@media (max-width: 640px) { .tree svg { max-width: none; } }
.ideas { display: grid; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); gap: 14px; margin-top: 16px; }
.idea { border: 1px solid var(--rule); border-radius: 12px; padding: 13px 14px; background: var(--panel); display: flex;
  flex-direction: column; gap: 8px; min-width: 0; }
.idea.best { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accentbg); }
.idea.dropped { opacity: .55; }
.idea .hd { display: flex; align-items: baseline; gap: 8px; }
.idea .id { font: 600 18px/1 var(--serif); color: var(--accent); }
.idea .tt { font-family: var(--serif); font-size: 14px; color: var(--ink); line-height: 1.35; }
.row { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.kv { display: grid; grid-template-columns: auto 1fr; gap: 3px 10px; font-size: 12.5px; }
.kv .k { color: var(--muted); }
.kv .v { font-variant-numeric: tabular-nums; }
details { font-size: 13px; color: var(--ink2); }
details summary { cursor: pointer; color: var(--muted); font-size: 12px; }
details p { margin: 6px 0 0; }
/* tables */
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th { text-align: left; font-weight: 600; color: var(--muted); font-size: 11.5px; text-transform: uppercase; letter-spacing: .06em;
  border-bottom: 1px solid var(--rule); padding: 6px 8px; white-space: nowrap; }
td { border-bottom: 1px solid var(--rule); padding: 7px 8px; vertical-align: middle; font-variant-numeric: tabular-nums; }
tr:last-child td { border-bottom: none; }
td.num { text-align: right; white-space: nowrap; }
.tablewrap { overflow-x: auto; }
.mono { font-family: var(--mono); font-size: 12px; }
/* debates */
.ladder td.elo { width: 45%; }
.elobar { height: 8px; background: var(--panel2); border-radius: 4px; position: relative; }
.elobar i { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 4px; background: var(--accent); }
.debates { display: grid; gap: 12px; }
.debate { border: 1px solid var(--rule); border-radius: 12px; padding: 12px 14px; background: var(--panel2); }
.debate .vs { display: flex; align-items: center; gap: 8px; font-weight: 600; }
.debate .side { font-family: var(--serif); font-size: 15px; }
.debate .side.win { color: var(--accent); }
.debate .side.lose { color: var(--muted); text-decoration: line-through; text-decoration-color: var(--rule); }
.debate p { margin: 6px 0 0; color: var(--ink2); font-size: 13px; }
/* hypotheses */
.hyp { border-left: 3px solid var(--rule); padding: 6px 0 6px 12px; margin: 8px 0; }
.hyp.supported { border-color: var(--hunter); } .hyp.refuted { border-color: var(--oxblood); }
.hyp.open, .hyp.inconclusive { border-color: var(--brass); } .hyp.testing, .hyp.planned { border-color: var(--navy); }
.hyp .st { font-family: var(--serif); font-size: 14.5px; }
.hyp .pr { color: var(--ink2); font-size: 12.5px; margin-top: 3px; }
.hgroup + .hgroup { margin-top: 14px; padding-top: 10px; border-top: 1px dashed var(--rule); }
/* notebook */
.feed { display: grid; gap: 0; max-height: 460px; overflow-y: auto; }
.note { padding: 10px 2px; border-bottom: 1px solid var(--rule); }
.note:last-child { border-bottom: none; }
.note .tx { font-family: var(--serif); font-size: 14.5px; line-height: 1.45; }
.note .meta { font-size: 11.5px; color: var(--muted); margin-top: 4px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
/* review, audit */
.audit { display: grid; gap: 8px; }
.audit .it { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 10px;
  border-radius: 9px; background: var(--panel2); font-size: 13px; }
.chart svg { width: 100%; height: auto; display: block; }
/* figures */
.figs { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 14px; }
.fig { border: 1px solid var(--rule); border-radius: 12px; overflow: hidden; background: #fff; display: flex; flex-direction: column; }
.fig .im { aspect-ratio: 4 / 3; display: grid; place-items: center; background: #fff; padding: 8px; }
.fig .im img { max-width: 100%; max-height: 100%; object-fit: contain; }
.fig .im .noimg { color: #8a8076; font-family: var(--serif); font-style: italic; font-size: 13px; }
.fig .cap { background: var(--panel); border-top: 1px solid var(--rule); padding: 8px 10px; display: flex; gap: 8px;
  align-items: center; justify-content: space-between; font-size: 12.5px; }
.fig .cap .nm { font-family: var(--mono); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.paperhead { display: flex; gap: 14px; align-items: center; justify-content: space-between; flex-wrap: wrap; margin-bottom: 14px; }
.paperhead .pt { font: 600 17px/1.3 var(--serif); }
.btn { display: inline-flex; align-items: center; gap: 6px; background: var(--accent); color: #fff; padding: 7px 13px;
  border-radius: 9px; font-weight: 600; font-size: 13px; }
:root[data-theme="dark"] .btn { color: #16131A; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) .btn { color: #16131A; } }
.btn:hover { text-decoration: none; filter: brightness(1.08); }
.tabs { display: flex; gap: 6px; flex-wrap: wrap; }
.tab { border: 1px solid var(--rule); background: var(--panel); color: var(--ink2); border-radius: 8px; padding: 3px 10px;
  font: inherit; font-size: 12px; cursor: pointer; }
.tab.on { background: var(--accentbg); color: var(--accent); border-color: var(--accent2); font-weight: 600; }
/* log */
.log { display: grid; gap: 4px; font-size: 12.5px; }
.log .l { display: grid; grid-template-columns: 128px 90px minmax(0, 1fr); gap: 10px; padding: 3px 0; }
.log .w { color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
.log .s { color: var(--accent); white-space: nowrap; }
.log .t { color: var(--ink2); overflow-wrap: anywhere; }
@media (max-width: 640px) {
  .wrap { padding: 18px 16px 48px; }
  h1 { font-size: 23px; }
  .facts { justify-content: flex-start; }
  .log .l { grid-template-columns: minmax(0, 1fr); gap: 0; padding: 6px 0; }
  .tl { grid-template-columns: 96px minmax(0, 1fr) 52px; }
  .stg .link { width: 10px; }
}
footer { margin-top: 26px; color: var(--muted); font-size: 12px; text-align: center; font-family: var(--serif); }
</style>
</head>
<body>
<div class="wrap" id="app"><p class="empty">Loading the session...</p></div>
<script id="gs-data" type="application/json">__DATA__</script>
<script>
(function () {
"use strict";
var EMBED = null;
try { EMBED = JSON.parse(document.getElementById("gs-data").textContent); } catch (e) { EMBED = null; }
var LIVE = EMBED === null;
var V = EMBED, lastText = "", fetchedAt = Date.now() / 1000, failed = false, figVersion = null;

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
    return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c];
  });
}
function fileUrl(p) { return LIVE && p ? "/files/" + String(p).split("/").map(encodeURIComponent).join("/") : null; }
function link(p, text) { var u = fileUrl(p); return u ? '<a href="' + u + '" target="_blank" rel="noopener">' + esc(text) + "</a>" : esc(text); }
function isNum(x) { return typeof x === "number" && isFinite(x); }
function fmtNum(x) {
  if (!isNum(x)) return "";
  var a = Math.abs(x);
  if (a === 0) return "0";
  if (a < 0.01) return x.toFixed(4);
  if (a < 1) return x.toFixed(3);
  if (a < 100) return x.toFixed(2);
  return x.toFixed(0);
}
function fmtGain(x) { return isNum(x) ? (x > 0 ? "+" : x < 0 ? "−" : "") + fmtNum(Math.abs(x)) : ""; }
function fmtCI(ci) { return ci && isNum(ci[0]) && isNum(ci[1]) ? "[" + fmtGain(ci[0]) + ", " + fmtGain(ci[1]) + "]" : ""; }
function fmtDur(s) {
  if (!isNum(s)) return "";
  if (s < 60) return Math.round(s) + " s";
  if (s < 3600) return Math.round(s / 60) + " min";
  var h = Math.floor(s / 3600), m = Math.round((s - h * 3600) / 60);
  return h + " h" + (m ? " " + m + " min" : "");
}
function fmtTime(t) {
  if (!isNum(t)) return "";
  var d = new Date(t * 1000);
  return d.toLocaleString(undefined, {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"});
}
function cls(x) { return String(x || "").toLowerCase().replace(/[^a-z]/g, ""); }
function chip(text, c) { return text ? '<span class="chip ' + esc(c || cls(text)) + '">' + esc(text) + "</span>" : ""; }
function stageName(s) {
  var st = (V.stages || []).filter(function (x) { return x.stage === s; })[0];
  return st ? st.label : s;
}
var FAMILY = [
  ["coder", "var(--accent)", "Coding"], ["engineer", "var(--accent)", "Coding"],
  ["critic", "var(--navy)", "Critics"], ["reviewer", "var(--navy)", "Critics"], ["verifier", "var(--navy)", "Critics"],
  ["referee", "var(--navy)", "Critics"], ["skeptic", "var(--navy)", "Critics"], ["checker", "var(--navy)", "Critics"],
  ["drafter", "var(--brass)", "Writing and figures"], ["enhancer", "var(--brass)", "Writing and figures"],
  ["figure", "var(--brass)", "Writing and figures"], ["plot", "var(--brass)", "Writing and figures"],
  ["diagram", "var(--brass)", "Writing and figures"], ["visual", "var(--brass)", "Writing and figures"],
  ["writer", "var(--brass)", "Writing and figures"]
];
function family(agent) {
  agent = String(agent || "");
  for (var i = 0; i < FAMILY.length; i++) if (agent.indexOf(FAMILY[i][0]) >= 0) return FAMILY[i];
  return ["", "var(--hunter)", "Ideas and planning"];
}

/* ---------- sections ---------- */
function header() {
  var p = V.project || {}, b = V.budget || {};
  var pct = isNum(b.used_h) && isNum(b.total_h) && b.total_h > 0 ? Math.min(100, 100 * b.used_h / b.total_h) : null;
  var live = LIVE ? (failed ? '<span class="live"><i class="dot off"></i>reconnecting</span>'
                            : '<span class="live"><i class="dot pulse"></i>live</span>')
                  : '<span class="live"><i class="dot off"></i>snapshot ' + esc(fmtTime(V.now)) + "</span>";
  var round = isNum(p.round) ? p.round + (isNum(p.max_rounds) ? " of " + p.max_rounds : "") : "";
  return '<header class="top"><div class="brand">' + seal() + '<div style="min-width:0"><div class="eyebrow">ResearchRSI</div><h1>' + esc(p.slug || "Research session") +
    '</h1><div class="problem">' + esc(p.problem || "") + "</div></div></div>" +
    '<div class="facts">' +
    fact("Stage", esc(stageName(p.stage))) +
    (round !== "" ? fact("Round", esc(round)) : "") +
    fact("Ideas", String((V.ideas || []).length)) +
    (isNum(b.used_h) ? '<div class="fact"><div class="k">Compute</div><div class="v">' + esc(b.used_h.toFixed(1)) +
      (isNum(b.total_h) ? " / " + esc(b.total_h.toFixed(0)) : "") + " h</div>" +
      (pct !== null ? '<div class="budgetbar"><i style="width:' + pct.toFixed(1) + '%"></i></div>' : "") + "</div>" : "") +
    '<div style="display:flex;flex-direction:column;gap:6px;align-items:flex-end">' + live +
    '<button class="theme" id="themebtn" type="button">' + themeLabel() + "</button></div>" +
    "</div></header>";
}
function fact(k, v) { return '<div class="fact"><div class="k">' + esc(k) + '</div><div class="v">' + v + "</div></div>"; }
function seal() {
  return '<svg class="seal" viewBox="0 0 44 44" aria-hidden="true"><circle cx="22" cy="22" r="21" fill="var(--accent)"/>' +
    '<circle cx="22" cy="22" r="17" fill="none" stroke="var(--panel)" stroke-opacity=".5" stroke-width="1"/>' +
    '<path d="M17 12 V30 H29" fill="none" stroke="var(--panel)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>' +
    '<circle cx="29" cy="14" r="2.2" fill="var(--panel)"/></svg>';
}

function stageMap() {
  var html = '<section class="panel" style="margin-bottom:18px"><h2>The research loop</h2>' +
    '<div class="sub">Each stage ends only when its gate holds on files. Dashed stages were not part of this run.</div><div class="stages">';
  (V.stages || []).forEach(function (s, i) {
    html += '<div class="stg ' + esc(s.status) + '">' + (i ? '<span class="link"></span>' : "") +
      '<span class="pill" title="' + esc(s.status) + '"><span class="n">' + (i + 1) + "</span>" + esc(s.label) + "</span></div>";
  });
  return html + "</div></section>";
}

function activity() {
  if (!V.has_activity) return "";
  var run = (V.running || []), rec = (V.recent || []).slice(-24);
  var left = '<section class="panel"><h2>Working now</h2><div class="sub">Agents the scientist has running at this moment.</div>';
  if (!run.length) left += '<p class="empty">No agent is running.</p>';
  else {
    left += '<div class="running">';
    run.forEach(function (r) {
      var f = family(r.agent);
      left += '<div class="run"><i class="dot pulse" style="background:' + f[1] + '"></i><div style="min-width:0"><div class="who">' +
        esc(r.agent) + (r.background ? ' <span class="chip ghost">background</span>' : "") + '</div><div class="what">' +
        esc(r.description) + '</div></div><div class="el" data-t0="' + esc(r.t0) + '">' + esc(fmtDur(r.seconds)) + "</div></div>";
    });
    left += "</div>";
  }
  left += "</section>";
  var right = '<section class="panel"><h2>Recent agent runs</h2><div class="sub">The last ' + rec.length +
    " finished runs on one time axis; bar length is wall time.</div>";
  if (!rec.length) right += '<p class="empty">No finished runs yet.</p>';
  else {
    var t0 = Math.min.apply(null, rec.map(function (r) { return r.t0; }));
    var t1 = Math.max.apply(null, rec.map(function (r) { return r.t1 || r.t0; }));
    var span = Math.max(1, t1 - t0), fams = {};
    right += '<div class="tl">';
    rec.slice().reverse().forEach(function (r) {
      var f = family(r.agent); fams[f[2]] = f[1];
      var l = 100 * (r.t0 - t0) / span, w = Math.max(0.6, 100 * ((r.t1 || r.t0) - r.t0) / span);
      right += '<div class="nm" title="' + esc(r.description) + '">' + esc(r.agent) + '</div><div class="tr" title="' +
        esc(r.description) + '"><i style="left:' + l.toFixed(2) + "%;width:" + Math.min(w, 100 - l).toFixed(2) +
        "%;background:" + f[1] + '"></i></div><div class="du">' + esc(fmtDur(r.seconds) + (r.cut ? " (cut)" : "")) + "</div>";
    });
    right += '</div><div class="legend">';
    Object.keys(fams).forEach(function (k) { right += '<span><i style="background:' + fams[k] + '"></i>' + esc(k) + "</span>"; });
    right += "</div>";
  }
  right += "</section>";
  return '<div class="grid g2">' + left + right + "</div>";
}

function ideaStatus(i) {
  var ph = i.full || i.subset;
  if (i.dropped) return "dropped";
  return ph && ph.label ? ph.label : "pending";
}
var STATUS_COLOR = {Good: "var(--hunter)", Bad: "var(--oxblood)", Engineer: "var(--brass)", pending: "var(--muted)", dropped: "var(--muted)"};

function tree() {
  var ideas = V.ideas || [];
  if (!ideas.length) return "";
  var cols = {}, keys = [];
  ideas.forEach(function (i) {
    var k = isNum(i.round) ? i.round : "pool";
    if (!(k in cols)) { cols[k] = []; keys.push(k); }
    cols[k].push(i);
  });
  keys.sort(function (a, b) { return (a === "pool" ? 1e9 : a) - (b === "pool" ? 1e9 : b); });
  // a tall column (a seed pool of 8) wraps into sub-columns of at most 4, labelled once
  var MAXR = 4, k2 = [], c2 = {}, label = {};
  keys.forEach(function (k) {
    for (var j = 0; j * MAXR < cols[k].length; j++) {
      var kk = k + "#" + j; k2.push(kk); c2[kk] = cols[k].slice(j * MAXR, (j + 1) * MAXR);
      label[kk] = j === 0 ? (k === "pool" ? "SEED POOL" : "ROUND " + k) : "";
    }
  });
  keys = k2; cols = c2;
  var colW = 150, rowH = 78, padX = 70, padY = 46;
  var maxRows = Math.max.apply(null, keys.map(function (k) { return cols[k].length; }));
  var W = padX * 2 + colW * Math.max(0, keys.length - 1), H = padY + rowH * Math.max(1, maxRows) + 10;
  W = Math.max(W, 520);
  var pos = {};
  keys.forEach(function (k, ci) {
    var list = cols[k], x = keys.length === 1 ? W / 2 : padX + ci * ((W - 2 * padX) / Math.max(1, keys.length - 1));
    var off = (maxRows - list.length) * rowH / 2;
    list.forEach(function (i, ri) { pos[i.id] = [x, padY + 22 + off + ri * rowH]; });
  });
  var s = '<svg width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Idea lineage by round">';
  keys.forEach(function (k) {
    var x = pos[cols[k][0].id][0];
    s += '<text x="' + x + '" y="20" text-anchor="middle" font-size="12" fill="var(--muted)" font-family="var(--sans)" letter-spacing="1">' +
      label[k] + "</text>";
  });
  ideas.forEach(function (i) {
    (i.parents || []).forEach(function (p) {
      if (!pos[p] || !pos[i.id]) return;
      var a = pos[p], b = pos[i.id], mx = (a[0] + b[0]) / 2;
      var good = /=Good/.test(String((i.evolved_from || []).join ? (i.evolved_from || []).join(";") : i.evolved_from));
      var d = Math.abs(a[0] - b[0]) < 5   // same column (a merged idea next to its parents): a bow out to the right
        ? "M" + (a[0] + 20) + " " + a[1] + " C" + (a[0] + 75) + " " + a[1] + " " + (b[0] + 75) + " " + b[1] + " " + (b[0] + 20) + " " + b[1]
        : "M" + (a[0] + 20) + " " + a[1] + " C" + mx + " " + a[1] + " " + mx + " " + b[1] + " " + (b[0] - 20) + " " + b[1];
      s += '<path d="' + d +
        '" fill="none" stroke="var(--accent2)" stroke-width="1.6" stroke-opacity="' + (good ? 0.95 : 0.7) + '"/>';
    });
  });
  ideas.forEach(function (i) {
    var p = pos[i.id], st = ideaStatus(i), c = STATUS_COLOR[st] || "var(--muted)";
    if (i.best) s += '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="25" fill="none" stroke="var(--accent)" stroke-width="2.5"/>';
    s += '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="19" fill="var(--panel)" stroke="' + c + '" stroke-width="2.4"' +
      (st === "pending" || st === "dropped" ? ' stroke-dasharray="4 3"' : "") + "/>";
    s += '<text x="' + p[0] + '" y="' + (p[1] + 5) + '" text-anchor="middle" font-size="14" font-weight="600" fill="var(--ink)" font-family="var(--serif)">' +
      esc(i.id) + "</text>";
    var g = (i.full && isNum(i.full.gain)) ? i.full.gain : (i.subset && isNum(i.subset.gain) ? i.subset.gain : null);
    s += '<text x="' + p[0] + '" y="' + (p[1] + 36) + '" text-anchor="middle" font-size="11" fill="' + c + '" font-family="var(--sans)" stroke="var(--panel)" stroke-width="5" stroke-linejoin="round" paint-order="stroke">' +
      esc(st === "pending" ? "pending" : st + (g !== null ? " " + fmtGain(g) : "")) + "</text>";
  });
  return s + "</svg>";
}

function ideaCard(i) {
  var st = ideaStatus(i), h = '<div class="idea' + (i.best ? " best" : "") + (i.dropped ? " dropped" : "") + '">';
  h += '<div class="hd"><span class="id">' + esc(i.id) + "</span>" + (i.best ? chip("best", "best") : "") +
    '<span style="margin-left:auto" class="row">' + chip(i.source, "ghost") + (i.stance && i.stance !== i.source ? chip(i.stance, "soft") : "") + "</span></div>";
  if (i.title) h += '<div class="tt">' + esc(i.title) + "</div>";
  h += '<div class="kv">';
  if (isNum(i.round)) h += '<span class="k">Round</span><span class="v">' + i.round + "</span>";
  if (isNum(i.novelty)) h += '<span class="k">Novelty</span><span class="v">' + fmtNum(i.novelty) + "</span>";
  if (isNum(i.elo)) h += '<span class="k">Elo</span><span class="v">' + Math.round(i.elo) + "</span>";
  ["subset", "full"].forEach(function (ph) {
    var x = i[ph];
    if (!x) return;
    h += '<span class="k">' + (ph === "subset" ? "Subset" : "Full set") + '</span><span class="v">' + chip(x.label) +
      (isNum(x.gain) ? " " + fmtGain(x.gain) : "") + (x.ci ? ' <span style="color:var(--muted)">' + fmtCI(x.ci) + "</span>" : "") +
      (x.attempts > 1 ? ' <span style="color:var(--muted)">(' + x.attempts + " tries)</span>" : "") + "</span>";
  });
  if (i.parents && i.parents.length) h += '<span class="k">From</span><span class="v">' + esc(i.parents.join(", ")) + "</span>";
  h += "</div>";
  if (i.hypotheses && i.hypotheses.length) {
    var counts = {};
    i.hypotheses.forEach(function (x) { var k = x.status || "open"; counts[k] = (counts[k] || 0) + 1; });
    h += '<div class="row">' + Object.keys(counts).map(function (k) { return chip(counts[k] + " " + k, cls(k)); }).join("") + "</div>";
  }
  if (i.reason) h += "<details><summary>Critic's reason</summary><p>" + esc(i.reason) + "</p></details>";
  return h + "</div>";
}

function ideasPanel() {
  var ideas = (V.ideas || []).slice();
  if (!ideas.length) return "";
  ideas.sort(function (a, b) { return (b.best ? 1 : 0) - (a.best ? 1 : 0); });
  var good = ideas.filter(function (i) { return ideaStatus(i) === "Good"; }).length;
  return '<section class="panel" style="margin-bottom:18px"><h2>Ideas and their lineage</h2><div class="sub">' +
    ideas.length + " ideas, " + good + " validated as Good. Columns are evaluation rounds; a line joins an evolved or merged idea to the ideas it came from; the purple ring marks the selected best.</div>" +
    '<div class="tree">' + tree() + '</div><div class="ideas">' + ideas.map(ideaCard).join("") + "</div>" +
    '<div class="legend"><span><i style="background:var(--hunter)"></i>Good</span><span><i style="background:var(--brass)"></i>Engineer</span>' +
    '<span><i style="background:var(--oxblood)"></i>Bad</span><span><i style="background:var(--muted)"></i>pending</span></div></section>';
}

function tournamentPanel() {
  var t = V.tournament;
  if (!t || (!(t.ladder || []).length && !(t.debates || []).length)) return "";
  var lad = t.ladder || [], lo = Infinity, hi = -Infinity;
  lad.forEach(function (r) { lo = Math.min(lo, r.elo); hi = Math.max(hi, r.elo); });
  var left = '<section class="panel"><h2>Tournament ladder</h2><div class="sub">Elo after ' + (t.rounds || 0) +
    " round(s) of pairwise debate. The seed pool is taken from the top.</div>";
  if (lad.length) {
    left += '<div class="tablewrap"><table class="ladder"><thead><tr><th>#</th><th>Idea</th><th>Elo</th><th></th><th class="num">Wins</th></tr></thead><tbody>';
    lad.forEach(function (r, k) {
      var w = hi > lo ? 18 + 82 * (r.elo - lo) / (hi - lo) : 60;
      left += "<tr><td>" + (k + 1) + '</td><td><b style="font-family:var(--serif)">' + esc(r.id) + "</b>" +
        (r.title ? '<div style="color:var(--muted);font-size:12px">' + esc(r.title) + "</div>" : "") + '</td><td class="num">' +
        Math.round(r.elo) + '</td><td class="elo"><div class="elobar"><i style="width:' + w.toFixed(1) + '%"></i></div></td><td class="num">' +
        r.wins + " of " + r.played + "</td></tr>";
    });
    left += "</tbody></table></div>";
  }
  left += "</section>";
  var deb = (t.debates || []).slice().reverse();
  var right = '<section class="panel"><h2>Debates</h2><div class="sub">An advocate for each idea, a skeptic against both, and a referee who decides.</div><div class="debates" style="max-height:520px;overflow-y:auto">';
  if (!deb.length) right += '<p class="empty">No debate has been held yet.</p>';
  deb.forEach(function (d) {
    var aw = d.winner === d.a, bw = d.winner === d.b;
    right += '<div class="debate"><div class="vs"><span class="chip ghost">' + (isNum(d.round) ? "Round " + d.round : esc(d.id || "")) +
      '</span><span class="side ' + (aw ? "win" : d.winner ? "lose" : "") + '">' + esc(d.a) + '</span><span style="color:var(--muted);font-weight:400">vs</span><span class="side ' +
      (bw ? "win" : d.winner ? "lose" : "") + '">' + esc(d.b) + "</span>" + (d.winner ? '<span style="margin-left:auto">' + chip("winner " + d.winner, "soft") + "</span>" : "") + "</div>";
    var why = d.reason || "";
    if (why.length > 240) right += "<details><summary>" + esc(why.slice(0, 220).replace(/\s+\S*$/, "")) + " \u2026</summary><p>" + esc(why) + "</p></details>";
    else if (why) right += "<p>" + esc(why) + "</p>";
    if (d.synthesis || d.synthesis_title) right += '<p style="font-family:var(--serif)"><span style="color:var(--muted)">Merged idea' +
      (d.synthesis ? " " + esc(d.synthesis) : "") + ": </span>" + esc(d.synthesis_title || "") + "</p>";
    if (LIVE && (d.transcript || d.verdict)) right += '<p style="font-size:12px">' + link(d.transcript || d.verdict, "Transcript and verdict") + "</p>";
    right += "</div>";
  });
  right += "</div></section>";
  return '<div class="grid g2">' + left + right + "</div>";
}

function hypothesesPanel() {
  var ideas = (V.ideas || []).filter(function (i) { return i.hypotheses && i.hypotheses.length; });
  if (!ideas.length) return "";
  var h = '<section class="panel"><h2>Hypotheses</h2><div class="sub">Each idea states what it predicts before code runs; the analyst marks the outcome with the file that shows it.</div>';
  ideas.forEach(function (i) {
    h += '<div class="hgroup"><div class="row" style="margin-bottom:2px"><b style="font-family:var(--serif);color:var(--accent)">' + esc(i.id) + "</b>" +
      (i.title ? '<span style="color:var(--muted);font-size:12.5px">' + esc(i.title) + "</span>" : "") + "</div>";
    i.hypotheses.forEach(function (x) {
      var s = x.status || "open";
      h += '<div class="hyp ' + cls(s) + '"><div class="row">' + chip(s, cls(s)) + '<span class="st">' + esc(x.statement) + "</span></div>";
      if (x.prediction) h += '<div class="pr"><b>Predicts:</b> ' + esc(x.prediction) + "</div>";
      if (x.falsifier) h += '<div class="pr"><b>Refuted if:</b> ' + esc(x.falsifier) + "</div>";
      if (x.reason) h += '<div class="pr">' + esc(x.reason) + (x.evidence ? " (" + link(x.evidence, "evidence") + ")" : "") + "</div>";
      h += "</div>";
    });
    h += "</div>";
  });
  return h + "</section>";
}

function notebookPanel() {
  var n = V.notebook || [];
  if (!n.length) return "";
  var h = '<section class="panel"><h2>Lab notebook</h2><div class="sub">What the team has learned, newest first. Every proposer and the evolver read it.</div><div class="feed">';
  n.forEach(function (x) {
    h += '<div class="note"><div class="tx">' + esc(x.text) + '</div><div class="meta">' + chip(x.kind, "soft") +
      (x.idea ? "<span>" + esc(x.idea) + "</span>" : "") + (x.author ? "<span>" + esc(x.author) + "</span>" : "") +
      (x.when ? "<span>" + esc(x.when) + "</span>" : "") + (x.evidence ? "<span>" + link(x.evidence, "evidence") + "</span>" : "") + "</div></div>";
  });
  return h + "</div></section>";
}

function ciBar(x, lo, hi) {
  if (!isNum(x.gain) && !x.ci) return "";
  var W = 130, H = 16, sx = function (v) { return 4 + (W - 8) * (v - lo) / Math.max(1e-12, hi - lo); };
  var s = '<svg width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H + '" aria-hidden="true">';
  s += '<line x1="' + sx(0) + '" x2="' + sx(0) + '" y1="1" y2="' + (H - 1) + '" stroke="var(--muted)" stroke-width="1" stroke-dasharray="2 2"/>';
  var c = x.superior ? "var(--hunter)" : (isNum(x.gain) && x.gain < 0 ? "var(--oxblood)" : "var(--brass)");
  if (x.ci && isNum(x.ci[0]) && isNum(x.ci[1])) s += '<line x1="' + sx(x.ci[0]) + '" x2="' + sx(x.ci[1]) + '" y1="8" y2="8" stroke="' + c + '" stroke-width="2.4" stroke-linecap="round"/>';
  if (isNum(x.gain)) s += '<circle cx="' + sx(x.gain) + '" cy="8" r="3.6" fill="' + c + '"/>';
  return s + "</svg>";
}

function experimentsPanel() {
  var ex = V.experiments || [];
  if (!ex.length) return "";
  var lo = 0, hi = 0;
  ex.forEach(function (x) {
    [x.gain].concat(x.ci || []).forEach(function (v) { if (isNum(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); } });
  });
  if (hi === lo) hi = lo + 1;
  var pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
  var b = V.budget || {};
  var h = '<section class="panel"><h2>Experiments</h2><div class="sub">' + ex.length + " experiment folders" +
    (isNum(b.used_h) ? ", " + b.used_h.toFixed(1) + " h of compute" + (isNum(b.total_h) ? " out of " + b.total_h.toFixed(0) + " h" : "") : "") +
    ". Gain is the improvement over the reference, with its 95% interval; the dashed line is zero.</div>";
  h += '<div class="tablewrap"><table><thead><tr><th>Folder</th><th>Idea</th><th>Kind</th><th>Verdict</th><th class="num">Gain</th><th>Interval</th><th class="num">Hours</th></tr></thead><tbody>';
  ex.forEach(function (x) {
    h += '<tr><td class="mono">' + link(x.folder + "/compare.json", x.name) + "</td><td>" + esc(x.idea || "") + "</td><td>" + esc(x.kind) +
      "</td><td>" + (x.label ? chip(x.label) : (x.validation ? chip("validation " + x.validation, x.validation === "pass" ? "pass" : "fail") : "")) +
      '</td><td class="num">' + esc(fmtGain(x.gain)) + "</td><td>" + ciBar(x, lo, hi) + '</td><td class="num">' + (isNum(x.hours) ? x.hours.toFixed(2) : "") + "</td></tr>";
  });
  return h + "</tbody></table></div></section>";
}

function reviewChart() {
  var r = V.review || {}, rounds = r.rounds || [];
  if (!rounds.length) return '<p class="empty">No review yet.</p>';
  var W = 360, H = 170, L = 30, R = 12, T = 12, B = 30, n = rounds.length;
  var sx = function (k) { return n === 1 ? (L + W - R) / 2 : L + (W - L - R) * k / (n - 1); };
  var sy = function (v) { return T + (H - T - B) * (1 - (v - 0) / 10); };
  var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Review score per round">';
  [0, 2, 4, 6, 8, 10].forEach(function (v) {
    s += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + sy(v) + '" y2="' + sy(v) + '" stroke="var(--rule)" stroke-width="1"/>' +
      '<text x="' + (L - 6) + '" y="' + (sy(v) + 4) + '" text-anchor="end" font-size="10" fill="var(--muted)">' + v + "</text>";
  });
  var th = r.threshold || 8;
  s += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + sy(th) + '" y2="' + sy(th) + '" stroke="var(--hunter)" stroke-width="1.4" stroke-dasharray="5 4"/>' +
    '<text x="' + (W - R) + '" y="' + (sy(th) - 5) + '" text-anchor="end" font-size="10.5" fill="var(--hunter)">accept at ' + th + "</text>";
  var pts = rounds.map(function (x, k) { return [sx(k), sy(isNum(x.score) ? x.score : 0)]; });
  if (pts.length > 1) s += '<polyline points="' + pts.map(function (p) { return p.join(","); }).join(" ") + '" fill="none" stroke="var(--accent)" stroke-width="2"/>';
  rounds.forEach(function (x, k) {
    s += '<circle cx="' + pts[k][0] + '" cy="' + pts[k][1] + '" r="5" fill="var(--accent)"/>' +
      '<text x="' + pts[k][0] + '" y="' + (pts[k][1] - 10) + '" text-anchor="middle" font-size="12" font-weight="600" fill="var(--ink)">' + esc(x.score) + "</text>" +
      '<text x="' + pts[k][0] + '" y="' + (H - 10) + '" text-anchor="middle" font-size="10.5" fill="var(--muted)">' +
      esc((x.cycle && x.cycle > 1 ? "c" + x.cycle + " " : "") + "r" + x.round + (x.paper ? " · " + String(x.paper).split("/").pop() : "")) + "</text>";
  });
  return s + "</svg>";
}

function verdictsPanel() {
  var h = '<div class="grid g3">';
  h += '<section class="panel"><h2>Peer review</h2><div class="sub">Rating out of 10 per review round; the loop revises until the dashed line.</div><div class="chart">' + reviewChart() + "</div></section>";
  h += '<section class="panel"><h2>Meta-review and audit</h2><div class="sub">The venue-bar decision and the four integrity checks.</div><div class="audit">';
  var meta = V.meta || [];
  h += '<div class="it"><span>Meta-review</span>' + (meta.length ? chip(meta[meta.length - 1].verdict) : chip("not yet", "ghost")) + "</div>";
  var A = V.audit || {};
  Object.keys(A).forEach(function (k) {
    h += '<div class="it"><span>' + esc(A[k].name) + "</span>" + (A[k].status ? chip(A[k].status) : chip("not yet", "ghost")) + "</div>";
  });
  h += "</div></section>";
  h += '<section class="panel"><h2>Sealed test split</h2><div class="sub">Scored once per promoted method, after selection on validation.</div><div class="audit">';
  var F = V.finals || [];
  if (!F.length) h += '<p class="empty">Not opened yet.</p>';
  F.forEach(function (f) {
    h += '<div class="it"><span><b>' + esc(f.idea) + "</b>" + (f.time ? ' <span style="color:var(--muted);font-size:12px">' + esc(String(f.time).replace("T", " ").slice(0, 16)) + "</span>" : "") +
      "</span>" + chip(f.status || "?", f.status === "ok" ? "ok" : "fail") + "</div>";
  });
  var L = V.limitations || {};
  if (L.rounds) h += '<div class="it"><span>Limitations of the baseline</span><span class="chip ghost">' + L.count + " in " + L.rounds + " round" + (L.rounds > 1 ? "s" : "") + "</span></div>";
  h += "</div></section></div>";
  return h;
}

function figuresPanel() {
  var P = V.papers || {}, vs = P.versions || [];
  if (!vs.length) return "";
  var cur = figVersion && vs.some(function (v) { return v.dir === figVersion; }) ? figVersion : (P.latest || vs[vs.length - 1].dir);
  var v = vs.filter(function (x) { return x.dir === cur; })[0] || vs[vs.length - 1];
  var h = '<section class="panel" style="margin-bottom:18px"><div class="paperhead"><div><h2>The paper</h2><div class="pt">' + esc(v.title || v.name || v.dir) +
    '</div><div class="sub" style="margin:2px 0 0">' + esc(v.dir) + (v.registered ? " · registered" : " · not registered yet") + "</div></div>" +
    '<div class="row">';
  if (vs.length > 1) {
    h += '<div class="tabs">' + vs.map(function (x) {
      return '<button type="button" class="tab' + (x.dir === v.dir ? " on" : "") + '" data-ver="' + esc(x.dir) + '">' + esc(x.dir.split("/").pop()) + "</button>";
    }).join("") + "</div>";
  }
  if (v.pdf && LIVE) h += '<a class="btn" href="' + fileUrl(v.pdf) + '" target="_blank" rel="noopener">Open PDF</a>';
  else if (v.pdf) h += '<span class="chip ghost mono">' + esc(v.pdf) + "</span>";
  h += "</div></div>";
  var figs = v.figures || [];
  if (!figs.length) h += '<p class="empty">No figures in this version yet.</p>';
  else {
    h += '<div class="figs">';
    figs.forEach(function (f) {
      var img = f.thumb ? '<img src="' + esc(f.thumb) + '" alt="' + esc(f.stem) + '" loading="lazy">' : '<span class="noimg">PDF only</span>';
      var target = f.pdf || f.image;
      h += '<div class="fig"><div class="im">' + (LIVE && target ? '<a href="' + fileUrl(target) + '" target="_blank" rel="noopener">' + img + "</a>" : img) +
        '</div><div class="cap"><span class="nm" title="' + esc(f.stem) + '">' + esc(f.stem) + "</span>" +
        (f.pass === true ? chip("critic pass", "pass") : f.pass === false ? chip("critic fail", "fail") : chip("no critique", "ghost")) + "</div>" +
        (f.note ? '<div style="padding:0 10px 9px;font-size:12px;color:var(--ink2);background:var(--panel)">' + esc(f.note) + "</div>" : "") + "</div>";
    });
    h += "</div>";
  }
  return h + "</section>";
}

function logPanel() {
  var L = V.log || [];
  if (!L.length) return "";
  var h = '<section class="panel"><h2>Session log</h2><div class="sub">The most recent decisions recorded by researchrsi.</div><div class="log">';
  L.forEach(function (e) {
    h += '<div class="l"><span class="w">' + esc(e.when) + '</span><span class="s">' + esc(stageName(e.stage)) + '</span><span class="t">' + esc(e.text) + "</span></div>";
  });
  return h + "</div></section>";
}

function render() {
  if (!V) return;
  var hyp = hypothesesPanel(), nb = notebookPanel();
  var mid = hyp && nb ? '<div class="grid g2">' + hyp + nb + "</div>" : (hyp || nb ? '<div class="grid">' + (hyp || nb) + "</div>" : "");
  var html = header() + stageMap() + activity() + ideasPanel() + tournamentPanel() + mid +
    '<div class="grid">' + experimentsPanel() + "</div>" + verdictsPanel() + figuresPanel() + '<div class="grid">' + logPanel() + "</div>" +
    "<footer>ResearchRSI · " + (LIVE ? "updates every few seconds" : "static snapshot") + " · state seq " + esc((V.project || {}).seq) + "</footer>";
  var y = window.scrollY;
  document.getElementById("app").innerHTML = html;
  window.scrollTo(0, y);
  var tb = document.getElementById("themebtn");
  if (tb) tb.onclick = cycleTheme;
  Array.prototype.forEach.call(document.querySelectorAll(".tab[data-ver]"), function (b) {
    b.onclick = function () { figVersion = b.getAttribute("data-ver"); render(); };
  });
}

/* ---------- theme ---------- */
var THEMES = ["auto", "light", "dark"];
function getTheme() { try { return localStorage.getItem("gs-dash-theme") || "auto"; } catch (e) { return "auto"; } }
function applyTheme(t) {
  if (t === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", t);
}
function themeLabel() { var t = getTheme(); return t === "auto" ? "Theme: auto" : t === "light" ? "Theme: light" : "Theme: dark"; }
function cycleTheme() {
  var t = THEMES[(THEMES.indexOf(getTheme()) + 1) % THEMES.length];
  try { localStorage.setItem("gs-dash-theme", t); } catch (e) {}
  applyTheme(t); render();
}
applyTheme(getTheme());

/* ---------- live ---------- */
function tick() {
  if (!V) return;
  var nowS = V.now + (Date.now() / 1000 - fetchedAt);
  Array.prototype.forEach.call(document.querySelectorAll("[data-t0]"), function (el) {
    el.textContent = fmtDur(nowS - parseFloat(el.getAttribute("data-t0")));
  });
}
function poll() {
  fetch("/api/state.json", {cache: "no-store"}).then(function (r) {
    if (!r.ok) throw new Error(r.status);
    return r.text();
  }).then(function (text) {
    var wasFailed = failed;
    failed = false;
    var data = JSON.parse(text);
    fetchedAt = Date.now() / 1000;
    var key = text.replace(/"now":\s*[0-9.]+/, "");
    if (key !== lastText || wasFailed) { lastText = key; V = data; render(); }
    else { V.now = data.now; }
  }).catch(function () {
    if (!failed) { failed = true; render(); }
  });
}
if (LIVE) { poll(); setInterval(poll, 4000); } else { render(); }
setInterval(tick, 1000);
})();
</script>
</body>
</html>
"""
