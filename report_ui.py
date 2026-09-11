#!/usr/bin/env python3
"""Local browser UI for compiling gl-sdk merged PR status reports.

Run:
    python3 report_ui.py
Then open:
    http://127.0.0.1:8765
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import subprocess
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

APP_ROOT = Path(__file__).resolve().parent
REPORT_SCRIPT = APP_ROOT / "merged_prs_report.py"
DATA_DIR = APP_ROOT / "data"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_REPO = "GDP-ADMIN/gl-sdk"
DEFAULT_BASE = "main"
DEFAULT_BASE_BRANCHES = [DEFAULT_BASE]
DEFAULT_AUTHORS = [
    "henry-wicaksono",
    "kevin-yauris",
    "denayaraha",
    "delfianura",
]
AUTHORS_FILE = DATA_DIR / "authors.txt"
BASE_BRANCHES_FILE = DATA_DIR / "base_branches.txt"
MAX_AUTHORS = 50
MAX_BASE_BRANCHES = 50
MAX_BODY_BYTES = 1_000_000

HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Team Status Reporter</title>
  <style>
    :root {
      color-scheme: dark;
      --bg: #0b1020;
      --panel: #121a2e;
      --panel-2: #18223a;
      --text: #e8eefc;
      --muted: #9ba9c7;
      --accent: #78a6ff;
      --accent-2: #6ee7b7;
      --danger: #f87171;
      --border: #263452;
      --shadow: rgba(0, 0, 0, 0.35);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: radial-gradient(circle at top left, #1a2b53 0, transparent 32rem), var(--bg);
      color: var(--text);
      overflow-x: hidden;
    }
    main { width: 100%; min-height: 100vh; padding: 24px; }
    header { margin-bottom: 22px; }
    h1 { margin: 0 0 8px; font-size: 30px; }
    p { color: var(--muted); line-height: 1.5; max-width: 78ch; }
    .grid { display: grid; grid-template-columns: minmax(300px, 360px) minmax(0, 1fr); gap: 18px; align-items: stretch; }
    .panel {
      background: linear-gradient(180deg, rgba(255,255,255,0.035), rgba(255,255,255,0.015)), var(--panel);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 18px;
      box-shadow: 0 20px 45px var(--shadow);
    }
    label { display: block; font-size: 13px; color: var(--muted); margin-bottom: 7px; }
    input[type="text"], input[type="date"], select, textarea {
      width: 100%;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px 12px;
      color: var(--text);
      background: #0d1427;
      outline: none;
    }
    textarea { min-height: 230px; resize: vertical; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
    .markdown-preview {
      min-height: 230px;
      padding: 16px 18px;
      border: 1px solid var(--border);
      border-radius: 12px;
      background: #0d1427;
      overflow: auto;
      line-height: 1.6;
      white-space: normal;
      flex: 1;
    }
    .markdown-preview ol { margin: 0; padding-left: 1.4em; }
    .markdown-preview li { margin: 0.18em 0; }
    .markdown-preview a { color: var(--accent); text-decoration: none; }
    .markdown-preview a:hover { text-decoration: underline; }
    .field { margin-bottom: 14px; }
    .authors, .base-branches { display: grid; gap: 8px; }
    .author-row, .base-row { display: flex; align-items: center; justify-content: space-between; gap: 9px; color: var(--text); font-size: 14px; }
    .author-pick, .base-name { display: flex; align-items: center; gap: 9px; min-width: 0; overflow-wrap: anywhere; }
    .base-name::before { content: "↳"; color: var(--accent-2); font-weight: 900; }
    .base-hint { margin: 6px 0 10px; color: var(--muted); font-size: 12px; line-height: 1.35; }
    .author-add, .base-add { display: flex; gap: 8px; margin-top: 10px; }
    .author-add input, .base-add input { flex: 1; }
    .actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }
    button {
      border: 0;
      border-radius: 10px;
      padding: 10px 14px;
      cursor: pointer;
      color: #061023;
      background: var(--accent);
      font-weight: 700;
    }
    button.secondary { background: var(--panel-2); color: var(--text); border: 1px solid var(--border); }
    button.danger { background: transparent; color: var(--danger); border: 1px solid var(--border); padding: 6px 9px; font-size: 12px; }
    button.success { background: var(--accent-2); }
    button:disabled { opacity: 0.55; cursor: not-allowed; }
    .status { margin-top: 12px; color: var(--muted); white-space: pre-wrap; }
    .status.error { color: var(--danger); }
    .sidebar-summary { margin-top: 12px; border-top: 1px solid var(--border); padding-top: 12px; color: var(--muted); font-size: 13px; }
    .sidebar-summary.hidden { display: none; }
    .sidebar-summary .summary-line { display: flex; justify-content: space-between; gap: 12px; padding: 3px 0; }
    .sidebar-summary .summary-line strong { color: var(--text); }
    .sidebar-summary .summary-heading { margin: 10px 0 4px; color: var(--text); font-weight: 800; }
    .cards { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }
    .compact-cards { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .card { background: linear-gradient(135deg, rgba(120,166,255,0.12), rgba(110,231,183,0.04)), var(--panel-2); border: 1px solid var(--border); border-radius: 14px; padding: 14px; }
    .card .value { font-size: 26px; font-weight: 800; margin-bottom: 4px; }
    .card .label { font-size: 12px; color: var(--muted); }
    .output-hero {
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 16px;
      margin-bottom: 14px;
      background:
        radial-gradient(circle at 100% 0%, rgba(120,166,255,0.22), transparent 22rem),
        linear-gradient(135deg, rgba(110,231,183,0.10), rgba(120,166,255,0.06));
    }
    .output-title { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin-bottom: 14px; }
    .output-title h2 { margin: 0 0 4px; font-size: 20px; }
    .output-title p { margin: 0; font-size: 13px; }
    .output-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(260px, 340px); gap: 14px; align-items: stretch; flex: 1; min-height: 0; }
    .insight-panel {
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
      background: linear-gradient(180deg, rgba(255,255,255,0.04), rgba(255,255,255,0.015)), #0d1427;
      overflow: auto;
      line-height: 1.45;
    }
    .insight-heading { margin: 0 0 10px; font-size: 14px; color: var(--text); font-weight: 800; }
    .pill-list { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0 14px; }
    .pill { border: 1px solid var(--border); border-radius: 999px; padding: 5px 9px; color: var(--text); background: rgba(120,166,255,0.10); font-size: 12px; }
    .insight-row { display: flex; justify-content: space-between; gap: 12px; border-top: 1px solid var(--border); padding: 8px 0; color: var(--muted); font-size: 13px; }
    .insight-row strong { color: var(--text); }
    .toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
    .toolbar-left, .toolbar-right { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
    .small-input { max-width: 210px; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { border-bottom: 1px solid var(--border); padding: 10px 8px; text-align: left; vertical-align: top; }
    th { color: var(--muted); font-weight: 700; background: rgba(255,255,255,0.025); position: sticky; top: 0; }
    td.number { white-space: nowrap; font-weight: 800; }
    td.number a { color: var(--accent); text-decoration: none; }
    .muted { color: var(--muted); }
    .tabs { display: flex; gap: 8px; margin: 18px 0 12px; }
    .tab { background: var(--panel-2); color: var(--text); border: 1px solid var(--border); }
    .tab.active { background: var(--accent); color: #061023; }
    .hidden { display: none; }
    .author-summary { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin-bottom: 16px; }
    .author-summary .card .value { font-size: 20px; }
    .include-cell { width: 36px; }
    .grid > section { min-width: 0; display: flex; }
    #markdownPanel { width: 100%; display: flex; flex-direction: column; min-height: calc(100vh - 124px); }
    #markdownPanel .actions { flex: 0 0 auto; }
    @media (max-width: 1180px) { .output-grid { grid-template-columns: 1fr; } }
    @media (max-width: 980px) { .grid { grid-template-columns: 1fr; } .cards { grid-template-columns: repeat(2, minmax(0, 1fr)); } #markdownPanel { min-height: auto; } }
  </style>
</head>
<body>
<main>
  <header>
    <h1>Team Status Reporter</h1>
    <p>Useful for preparing status reports for selected team members in preparation for an internal sync-up.</p>
  </header>

  <section class="grid">
    <aside class="panel">
      <div class="field">
        <label for="repo">Repository</label>
        <input id="repo" type="text" value="GDP-ADMIN/gl-sdk" />
      </div>
      <div class="field">
        <label>Base branches</label>
        <div class="base-hint">Add every target branch you want included. The report queries each base branch.</div>
        <div id="baseBranches" class="base-branches"></div>
        <div class="base-add">
          <input id="newBase" type="text" placeholder="Add base branch, e.g. main or release/1.2" />
          <button id="addBase" class="secondary" type="button">Add</button>
        </div>
      </div>
      <div class="field">
        <label for="start">Start date, inclusive</label>
        <input id="start" type="date" />
      </div>
      <div class="field">
        <label for="end">End date, inclusive</label>
        <input id="end" type="date" />
      </div>
      <div class="field">
        <label>Authors</label>
        <div id="authors" class="authors"></div>
        <div class="author-add">
          <input id="newAuthor" type="text" placeholder="Add GitHub username" />
          <button id="addAuthor" class="secondary" type="button">Add</button>
        </div>
      </div>
      <div class="field">
        <label for="reportOrder">Grouping order</label>
        <select id="reportOrder">
          <option value="status-first" selected>Status first</option>
          <option value="category-first">Category first</option>
        </select>
      </div>
      <div class="actions">
        <button id="run">Compile report</button>
      </div>
      <div id="status" class="status">Ready.</div>
      <div id="sidebarSummary" class="sidebar-summary hidden"></div>
    </aside>

    <section>
      <div id="markdownPanel" class="panel">
        <div id="outputHero" class="output-hero"></div>
        <div class="output-grid">
          <div id="markdownPreview" class="markdown-preview">No report compiled yet.</div>
          <aside id="insightPanel" class="insight-panel"></aside>
        </div>
      </div>
    </section>
  </section>
</main>

<script>
const state = { prs: [], wipPrs: [], meta: null, authors: [], baseBranches: [], reportOrder: "status-first", markdownRaw: "" };

function $(id) { return document.getElementById(id); }
function todayIso() { return new Date().toISOString().slice(0, 10); }
function addDaysIso(days) { const d = new Date(); d.setDate(d.getDate() + days); return d.toISOString().slice(0, 10); }
function fmt(n) { return Number(n || 0).toLocaleString(); }
function setStatus(text, isError=false) { const el = $("status"); el.textContent = text; el.classList.toggle("error", isError); }
function escapeMd(text) { return String(text || "").replace(/\|/g, "\\|"); }
function escapeHtml(text) {
  return String(text || "").replace(/[&<>"\']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[ch]));
}
function escapeAttr(text) {
  return escapeHtml(text).replace(/`/g, "&#96;");
}
function libraryFromTitle(title) {
  const match = String(title || "").trim().match(/^[a-zA-Z][a-zA-Z0-9-]*\s*\(([^)]+)\)\s*!?:/);
  return match ? match[1].trim() : "unknown";
}
function prLibrary(pr) { return (!pr.library || pr.library === "unknown") ? libraryFromTitle(pr.title) : pr.library; }
function formatPrTitle(title) {
  return String(title || "").replace(/^(\s*[a-zA-Z][a-zA-Z0-9-]*)\s*\([^)]+\)\s*!?:\s*/, "$1 — ");
}

async function init() {
  $("start").value = addDaysIso(-7);
  $("end").value = todayIso();
  $("run").addEventListener("click", compileReport);
  $("addBase").addEventListener("click", addBaseBranch);
  $("newBase").addEventListener("keydown", ev => { if (ev.key === "Enter") addBaseBranch(); });
  $("addAuthor").addEventListener("click", addAuthor);
  $("newAuthor").addEventListener("keydown", ev => { if (ev.key === "Enter") addAuthor(); });
  $("reportOrder").addEventListener("change", ev => {
    state.reportOrder = ev.target.value;
    renderOutputs();
  });
  renderOutputShell();
  await loadConfig();
}

async function loadConfig() {
  try {
    const response = await fetch("/api/config");
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Config request failed");
    $("repo").value = data.repo || $("repo").value;
    state.baseBranches = parseBaseBranches(data.bases || data.base || "main");
    state.authors = data.authors || [];
    if (data.report_order) state.reportOrder = data.report_order;
    $("reportOrder").value = state.reportOrder;
    renderBaseBranches();
    renderAuthors();
    renderOutputShell();
  } catch (err) {
    setStatus(String(err.message || err), true);
  }
}

function renderBaseBranches() {
  const el = $("baseBranches");
  el.innerHTML = state.baseBranches.map(base => {
    const safeText = escapeHtml(base);
    const safeAttr = escapeAttr(base);
    return `<div class="base-row">
      <span class="base-name"><code>${safeText}</code></span>
      <button class="danger" type="button" data-base="${safeAttr}">Delete</button>
    </div>`;
  }).join("");
  document.querySelectorAll("button[data-base]").forEach(btn => {
    btn.addEventListener("click", () => deleteBaseBranch(btn.dataset.base));
  });
}

async function saveBaseBranches(nextBaseBranches) {
  const response = await fetch("/api/base-branches", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ base_branches: nextBaseBranches }),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Saving base branches failed");
  state.baseBranches = data.base_branches || [];
  renderBaseBranches();
  renderOutputShell();
  setStatus(`Saved ${state.baseBranches.length} base branch(es).`);
}

async function addBaseBranch() {
  const input = $("newBase");
  const branches = parseBaseBranches(input.value);
  if (!branches.length) return;
  try {
    await saveBaseBranches([...state.baseBranches, ...branches]);
    input.value = "";
  } catch (err) {
    setStatus(String(err.message || err), true);
  }
}

async function deleteBaseBranch(base) {
  try {
    await saveBaseBranches(state.baseBranches.filter(item => item !== base));
  } catch (err) {
    setStatus(String(err.message || err), true);
  }
}

function renderAuthors() {
  const selected = new Set(selectedAuthors());
  $("authors").innerHTML = state.authors.map(a => {
    const safe = escapeHtml(a);
    const checked = selected.size === 0 || selected.has(a) ? "checked" : "";
    return `<div class="author-row">
      <label class="author-pick"><input type="checkbox" name="author" value="${safe}" ${checked} /> ${safe}</label>
      <button class="danger" type="button" data-author="${safe}">Delete</button>
    </div>`;
  }).join("");
  document.querySelectorAll("button[data-author]").forEach(btn => {
    btn.addEventListener("click", () => deleteAuthor(btn.dataset.author));
  });
  document.querySelectorAll('input[name="author"]').forEach(input => {
    input.addEventListener("change", renderOutputShell);
  });
}

async function saveAuthors(nextAuthors) {
  const response = await fetch("/api/authors", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ authors: nextAuthors }),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Saving authors failed");
  state.authors = data.authors || [];
  renderAuthors();
  setStatus(`Saved ${state.authors.length} author(s).`);
}

async function addAuthor() {
  const input = $("newAuthor");
  const author = input.value.trim();
  if (!author) return;
  try {
    await saveAuthors([...state.authors, author]);
    input.value = "";
  } catch (err) {
    setStatus(String(err.message || err), true);
  }
}

async function deleteAuthor(author) {
  try {
    await saveAuthors(state.authors.filter(a => a !== author));
  } catch (err) {
    setStatus(String(err.message || err), true);
  }
}

function selectedAuthors() {
  return [...document.querySelectorAll('input[name="author"]:checked')].map(el => el.value);
}

function parseBaseBranches(raw) {
  return [...new Set(String(raw || "")
    .split(/[\n,]/)
    .map(part => part.trim())
    .filter(Boolean))];
}

async function compileReport() {
  const payload = {
    repo: $("repo").value.trim(),
    base_branches: state.baseBranches,
    start: $("start").value,
    end: $("end").value,
    authors: selectedAuthors(),
    report_order: state.reportOrder,
  };
  if (!payload.repo || !payload.start || !payload.end || payload.authors.length === 0 || payload.base_branches.length === 0) {
    setStatus("Repository, base branch(es), start, end, and at least one author are required.", true);
    return;
  }
  $("run").disabled = true;
  setStatus("Compiling report via gh...", false);
  try {
    const response = await fetch("/api/report", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Report request failed");
    state.prs = data.prs || [];
    state.wipPrs = data.wip_prs || [];
    state.meta = data.meta;
    render();
    setStatus(`Compiled ${state.prs.length} Done PR(s) and ${state.wipPrs.length} WIP PR(s).`, false);
  } catch (err) {
    setStatus(String(err.message || err), true);
  } finally {
    $("run").disabled = false;
  }
}

function includedPrs() { return state.prs || []; }
function wipPrs() { return state.wipPrs || []; }

function summary(prs) {
  return prs.reduce((acc, pr) => {
    acc.count += 1;
    const library = prLibrary(pr);
    acc.byLibrary[library] ||= { count: 0, prs: [] };
    acc.byLibrary[library].count += 1;
    acc.byLibrary[library].prs.push(pr);
    return acc;
  }, { count: 0, byLibrary: {} });
}

function sortedLibraries(sectionSummary) {
  return Object.entries(sectionSummary.byLibrary)
    .sort((a,b) => b[1].count - a[1].count || a[0].localeCompare(b[0]));
}

function sortedPrs(prs) {
  return prs.slice().sort((a,b) => String(a.title || "").localeCompare(String(b.title || "")) || a.number - b.number);
}

function addPrList(lines, prs, indentLevel) {
  const indent = "    ".repeat(indentLevel);
  const sorted = sortedPrs(prs);
  if (!sorted.length) {
    lines.push(`${indent}1. None`);
    return;
  }
  sorted.forEach((pr, prIndex) => {
    lines.push(`${indent}${prIndex + 1}. [#${pr.number}](${pr.url}): ${escapeMd(formatPrTitle(pr.title))}`);
  });
}

function addStatusSection(lines, sectionIndex, label, sectionSummary) {
  lines.push(`${sectionIndex}. ${label}:`);
  const libraries = sortedLibraries(sectionSummary);
  if (!libraries.length) {
    lines.push(`    1. None`);
    return;
  }
  libraries.forEach(([library, item], libraryIndex) => {
    lines.push(`    ${libraryIndex + 1}. ${library}:`);
    addPrList(lines, item.prs, 2);
  });
}

function addCategorySection(lines, sectionIndex, library, doneItem, wipItem) {
  lines.push(`${sectionIndex}. ${library}:`);
  lines.push(`    1. Done:`);
  addPrList(lines, (doneItem || {}).prs || [], 2);
  lines.push(`    2. WIP:`);
  addPrList(lines, (wipItem || {}).prs || [], 2);
}

function render() {
  renderSummary();
  renderOutputs();
}

function renderSummary() {
  const done = includedPrs();
  const wip = wipPrs();
  const s = summary(done.concat(wip));
  const doneSummary = summary(done);
  const wipSummary = summary(wip);
  const entries = Object.entries(s.byLibrary).sort((a,b) => b[1].count - a[1].count || a[0].localeCompare(b[0]));
  const el = $("sidebarSummary");
  if (!s.count) {
    el.classList.add("hidden");
    el.innerHTML = "";
    return;
  }
  el.classList.remove("hidden");
  el.innerHTML = `
    <div class="summary-line"><span>Done</span><strong>${fmt(doneSummary.count)} PRs</strong></div>
    <div class="summary-line"><span>WIP</span><strong>${fmt(wipSummary.count)} PRs</strong></div>
    <div class="summary-line"><span>Categories</span><strong>${fmt(entries.length)}</strong></div>
    <div class="summary-heading">By category</div>
    ${entries.map(([library, item]) => {
      const doneCount = (doneSummary.byLibrary[library] || {}).count || 0;
      const wipCount = (wipSummary.byLibrary[library] || {}).count || 0;
      return `<div class="summary-line"><span>${library}</span><strong>${fmt(doneCount)} done / ${fmt(wipCount)} WIP</strong></div>`;
    }).join("")}
  `;
}

function buildMarkdown() {
  const done = includedPrs();
  const wip = wipPrs();
  const doneSummary = summary(done);
  const wipSummary = summary(wip);
  const combinedSummary = summary(done.concat(wip));
  const lines = [];
  if (!done.length && !wip.length) return "No matching PRs.";

  if (state.reportOrder === "category-first") {
    sortedLibraries(combinedSummary).forEach(([library], libraryIndex) => {
      addCategorySection(lines, libraryIndex + 1, library, doneSummary.byLibrary[library], wipSummary.byLibrary[library]);
    });
    return lines.join("\n");
  }

  addStatusSection(lines, 1, "Done", doneSummary);
  addStatusSection(lines, 2, "WIP", wipSummary);

  return lines.join("\n");
}

function renderOutputs() {
  state.markdownRaw = buildMarkdown();
  $("markdownPreview").innerHTML = renderMarkdownPreview(state.markdownRaw);
  renderOutputShell();
}

function topLibraries(limit=6) {
  const done = includedPrs();
  const wip = wipPrs();
  const s = summary(done.concat(wip));
  const doneSummary = summary(done);
  const wipSummary = summary(wip);
  return sortedLibraries(s)
    .slice(0, limit)
    .map(([library]) => ({
      library,
      done: (doneSummary.byLibrary[library] || {}).count || 0,
      wip: (wipSummary.byLibrary[library] || {}).count || 0,
    }));
}

function renderOutputShell() {
  const done = includedPrs();
  const wip = wipPrs();
  const libraries = topLibraries();
  const hasReport = Boolean(done.length || wip.length || state.meta);
  const bases = (state.meta && state.meta.bases) || state.baseBranches;
  const orderLabel = state.reportOrder === "category-first" ? "Category first" : "Status first";
  $("outputHero").innerHTML = `
    <div class="output-title">
      <div>
        <h2>${hasReport ? "Report workspace" : "Ready to compile"}</h2>
        <p>${hasReport ? `Copy the polished markdown or scan the snapshot before sharing. Current grouping: ${orderLabel.toLowerCase()}.` : `Choose authors and one or more base branches, then compile the report. Current grouping: ${orderLabel.toLowerCase()}.`}</p>
      </div>
      <button id="copyMarkdownHero" class="secondary" type="button">Copy markdown</button>
    </div>
    <div class="cards">
      <div class="card"><div class="value">${fmt(done.length)}</div><div class="label">Done PRs</div></div>
      <div class="card"><div class="value">${fmt(wip.length)}</div><div class="label">WIP PRs</div></div>
      <div class="card"><div class="value">${fmt(libraries.length)}</div><div class="label">Categories shown</div></div>
      <div class="card"><div class="value">${fmt(bases.length)}</div><div class="label">Base branches</div></div>
    </div>`;
  $("copyMarkdownHero").addEventListener("click", copyMarkdown);

  $("insightPanel").innerHTML = `
    <div class="insight-heading">Report snapshot</div>
    <div class="muted">Grouping order</div>
    <div class="pill-list"><span class="pill">${escapeHtml(orderLabel)}</span></div>
    <div class="muted">Base branches</div>
    <div class="pill-list">${bases.length ? bases.map(base => `<span class="pill">${escapeHtml(base)}</span>`).join("") : `<span class="pill">Add a branch</span>`}</div>
    <div class="muted">Authors</div>
    <div class="pill-list">${selectedAuthors().map(author => `<span class="pill">${escapeHtml(author)}</span>`).join("") || `<span class="pill">Select authors</span>`}</div>
    <div class="insight-heading">Top categories</div>
    ${libraries.length ? libraries.map(item => `<div class="insight-row"><span>${escapeHtml(item.library)}</span><strong>${fmt(item.done)} done / ${fmt(item.wip)} WIP</strong></div>`).join("") : `<p class="muted">Compile a report to fill this side with category counts instead of empty space.</p>`}
    `;
}

async function copyMarkdown() {
  await navigator.clipboard.writeText(state.markdownRaw || buildMarkdown());
  setStatus("Markdown copied to clipboard.");
}

function renderInlineMarkdown(text) {
  const raw = String(text || "");
  const linkRe = /\[([^\]]+)\]\(([^)]+)\)/g;
  let lastIndex = 0;
  let result = "";
  for (const match of raw.matchAll(linkRe)) {
    const [full, label, url] = match;
    const index = match.index || 0;
    result += escapeHtml(raw.slice(lastIndex, index));
    result += `<a href="${escapeAttr(url)}" target="_blank" rel="noreferrer">${escapeHtml(label)}</a>`;
    lastIndex = index + full.length;
  }
  result += escapeHtml(raw.slice(lastIndex));
  return result;
}

function renderMarkdownPreview(markdown) {
  const lines = String(markdown || "").split(/\r?\n/);
  if (!lines.some(line => line.trim())) return "No report compiled yet.";
  const out = [];
  let currentLevel = -1;

  const closeOne = () => {
    out.push("</li></ol>");
    currentLevel -= 1;
  };

  for (const line of lines) {
    if (!line.trim()) continue;
    const match = line.match(/^(\s*)(\d+)\.\s+(.*)$/);
    if (!match) {
      while (currentLevel >= 0) closeOne();
      out.push(`<p>${renderInlineMarkdown(line)}</p>`);
      continue;
    }

    const indentLevel = Math.floor(match[1].length / 4);
    const text = match[3];

    while (currentLevel > indentLevel) {
      closeOne();
    }
    if (currentLevel === indentLevel) {
      if (currentLevel >= 0) out.push("</li>");
    } else {
      while (currentLevel < indentLevel) {
        out.push("<ol>");
        currentLevel += 1;
      }
    }

    out.push(`<li>${renderInlineMarkdown(text)}`);
  }

  while (currentLevel >= 0) closeOne();
  return out.join("");
}


init();
</script>
</body>
</html>
"""


def json_response(handler: BaseHTTPRequestHandler, status: HTTPStatus, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, indent=2).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def html_response(handler: BaseHTTPRequestHandler) -> None:
    body = HTML.encode("utf-8")
    handler.send_response(HTTPStatus.OK)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def read_json_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    content_length = handler.headers.get("Content-Length")
    if not content_length:
        raise ValueError("missing request body")
    try:
        size = int(content_length)
    except ValueError as exc:
        raise ValueError("invalid Content-Length") from exc
    if size > MAX_BODY_BYTES:
        raise ValueError(f"request body too large; max {MAX_BODY_BYTES} bytes")
    raw = handler.rfile.read(size)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON body: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("JSON body must be an object")
    return payload


def default_authors_text() -> str:
    return "\n".join(DEFAULT_AUTHORS) + "\n"


def default_base_branches_text() -> str:
    return "\n".join(DEFAULT_BASE_BRANCHES) + "\n"


def read_base_branches() -> list[str]:
    if not BASE_BRANCHES_FILE.exists():
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        BASE_BRANCHES_FILE.write_text(default_base_branches_text(), encoding="utf-8")
    raw_bases = [line.strip() for line in BASE_BRANCHES_FILE.read_text(encoding="utf-8").splitlines()]
    try:
        bases = normalize_base_branches(raw_bases)
    except ValueError:
        bases = DEFAULT_BASE_BRANCHES.copy()
        write_base_branches(bases)
    return bases


def read_authors() -> list[str]:
    if not AUTHORS_FILE.exists():
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        AUTHORS_FILE.write_text(default_authors_text(), encoding="utf-8")
    raw_authors = [line.strip() for line in AUTHORS_FILE.read_text(encoding="utf-8").splitlines()]
    authors: list[str] = []
    seen: set[str] = set()
    for author in raw_authors:
        if author and author not in seen:
            authors.append(author)
            seen.add(author)
    if not authors:
        authors = DEFAULT_AUTHORS.copy()
        write_authors(authors)
    return authors


def validate_author_name(author: str) -> str:
    clean = author.strip()
    if not clean:
        raise ValueError("author names must be non-empty")
    if len(clean) > 39 or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", clean):
        raise ValueError(f"invalid GitHub username: {clean}")
    return clean


def normalize_authors(value: Any, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or (not value and not allow_empty):
        raise ValueError("authors must be a non-empty list")
    authors: list[str] = []
    seen: set[str] = set()
    for author in value:
        if not isinstance(author, str):
            raise ValueError("authors must only contain strings")
        clean = validate_author_name(author)
        if clean not in seen:
            authors.append(clean)
            seen.add(clean)
    if len(authors) > MAX_AUTHORS:
        raise ValueError(f"authors list cannot exceed {MAX_AUTHORS} entries")
    return authors


def normalize_base_branches(value: Any, *, allow_empty: bool = False) -> list[str]:
    if isinstance(value, str):
        raw_values = [value]
    elif isinstance(value, list):
        raw_values = value
    else:
        raise ValueError("base branches must be a string or list of strings")

    bases: list[str] = []
    seen: set[str] = set()
    for raw in raw_values:
        if not isinstance(raw, str):
            raise ValueError("base branches must only contain strings")
        for branch in [part.strip() for part in raw.split(",")]:
            if not branch:
                continue
            clean = validate_ref(branch, "base")
            if clean not in seen:
                bases.append(clean)
                seen.add(clean)

    if not bases and not allow_empty:
        raise ValueError("at least one base branch is required")
    if len(bases) > MAX_BASE_BRANCHES:
        raise ValueError(f"base branches list cannot exceed {MAX_BASE_BRANCHES} entries")
    return bases


def write_base_branches(base_branches: list[str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    BASE_BRANCHES_FILE.write_text("\n".join(base_branches) + "\n", encoding="utf-8")


def write_authors(authors: list[str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    AUTHORS_FILE.write_text("\n".join(authors) + "\n", encoding="utf-8")


def save_authors(payload: dict[str, Any]) -> dict[str, Any]:
    authors = normalize_authors(payload.get("authors"), allow_empty=True)
    if not authors:
        raise ValueError("at least one author is required")
    write_authors(authors)
    return {"authors": authors, "path": str(AUTHORS_FILE)}


def save_base_branches(payload: dict[str, Any]) -> dict[str, Any]:
    if "base_branches" in payload:
        raw_base_branches = payload["base_branches"]
    elif "bases" in payload:
        raw_base_branches = payload["bases"]
    else:
        raw_base_branches = payload.get("base")
    base_branches = normalize_base_branches(raw_base_branches, allow_empty=True)
    if not base_branches:
        raise ValueError("at least one base branch is required")
    write_base_branches(base_branches)
    return {"base_branches": base_branches, "bases": base_branches, "path": str(BASE_BRANCHES_FILE)}


def require_text(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} is required")
    return value.strip()


def validate_repo(value: str) -> str:
    if value.count("/") != 1 or any(part in {"", ".", ".."} for part in value.split("/")):
        raise ValueError("repo must use OWNER/REPO format")
    return value


def validate_ref(value: str, name: str) -> str:
    invalid_chars = set(" \\~^:?*[]")
    if any(char in invalid_chars for char in value) or value.startswith((".", "/")):
        raise ValueError(f"invalid {name}")
    return value


VALID_REPORT_ORDERS = {"status-first", "category-first"}


def validate_report_order(value: Any) -> str:
    if value is None:
        return "status-first"
    if not isinstance(value, str):
        raise ValueError("report_order must be a string")
    clean = value.strip()
    if clean not in VALID_REPORT_ORDERS:
        raise ValueError("report_order must be status-first or category-first")
    return clean


def validate_iso_date(value: str, key: str) -> str:
    try:
        dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{key} must be YYYY-MM-DD") from exc
    return value


def validate_authors(value: Any) -> list[str]:
    authors = normalize_authors(value)
    configured = set(read_authors())
    unsupported = [author for author in authors if author not in configured]
    if unsupported:
        raise ValueError(f"unsupported author(s): {', '.join(unsupported)}")
    return authors


TITLE_LIBRARY_RE = re.compile(r"^\s*[A-Za-z][A-Za-z0-9-]*\s*\(([^)]+)\)\s*!?:")


def library_from_title(title: Any) -> str:
    match = TITLE_LIBRARY_RE.match(str(title or ""))
    return match.group(1).strip() if match else "unknown"


def sanitize_pr(pr: Any, *, status: str) -> dict[str, Any]:
    """Keep only report-facing fields and derive library from the PR title."""
    if not isinstance(pr, dict):
        raise RuntimeError("report script returned a non-object PR item")
    allowed = ["number", "title", "author", "merged_at", "url", "base", "head", "merge_commit"]
    sanitized = {key: pr.get(key) for key in allowed}
    sanitized["status"] = status
    sanitized["library"] = library_from_title(sanitized.get("title"))
    return sanitized


def run_report_script(repo: str, base_branches: list[str], authors: list[str], *, query_status: str, report_status: str, start: str | None = None, end: str | None = None) -> list[dict[str, Any]]:
    cmd = [
        sys.executable,
        str(REPORT_SCRIPT),
        "--repo",
        repo,
        "--format",
        "json",
        "--status",
        query_status,
    ]
    for base in base_branches:
        cmd.extend(["--base", base])
    if query_status == "merged":
        if not start or not end:
            raise ValueError("start and end are required for Done PRs")
        cmd.extend(["--start", start, "--end", end])
    for author in authors:
        cmd.extend(["--author", author])

    completed = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
    if completed.returncode != 0:
        raise RuntimeError(
            "report script failed\n"
            f"status={query_status}\n"
            f"exit_code={completed.returncode}\n"
            f"stdout={completed.stdout}\n"
            f"stderr={completed.stderr}"
        )

    try:
        prs = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"report script returned invalid JSON: {completed.stdout[:500]}") from exc
    if not isinstance(prs, list):
        raise RuntimeError("report script JSON output was not a list")
    return [sanitize_pr(pr, status=report_status) for pr in prs]


def compile_report(payload: dict[str, Any]) -> dict[str, Any]:
    if not REPORT_SCRIPT.exists():
        raise RuntimeError(f"missing report script: {REPORT_SCRIPT}")

    repo = validate_repo(require_text(payload, "repo"))
    base_branches = normalize_base_branches(payload.get("base_branches") or payload.get("base"))
    start = validate_iso_date(require_text(payload, "start"), "start")
    end = validate_iso_date(require_text(payload, "end"), "end")
    authors = validate_authors(payload.get("authors"))
    report_order = validate_report_order(payload.get("report_order"))
    if start > end:
        raise ValueError("start must be before or equal to end")

    prs = run_report_script(repo, base_branches, authors, query_status="merged", report_status="done", start=start, end=end)
    wip_prs = run_report_script(repo, base_branches, authors, query_status="open", report_status="wip")

    return {
        "meta": {
            "repo": repo,
            "base": base_branches[0],
            "bases": base_branches,
            "start": start,
            "end": end,
            "authors": authors,
            "report_order": report_order,
            "compiled_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        },
        "prs": prs,
        "wip_prs": wip_prs,
    }


def slug_part(value: str) -> str:
    return "".join(char if char.isalnum() or char in "-_" else "-" for char in value).strip("-")[:80] or "report"


def csv_text(prs: list[dict[str, Any]]) -> str:
    output = io.StringIO()
    fields = ["number", "title", "status", "library", "author", "merged_at", "url", "base", "head", "merge_commit"]
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(prs)
    return output.getvalue()


def save_report(payload: dict[str, Any]) -> dict[str, Any]:
    fmt = payload.get("format")
    if fmt not in {"markdown", "json", "csv"}:
        raise ValueError("format must be markdown, json, or csv")
    prs = payload.get("prs")
    wip_prs = payload.get("wip_prs", [])
    if not isinstance(prs, list):
        raise ValueError("prs must be a list")
    if not isinstance(wip_prs, list):
        raise ValueError("wip_prs must be a list")
    raw_meta = payload.get("meta")
    meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    start = slug_part(str(meta.get("start") or "start"))
    end = slug_part(str(meta.get("end") or "end"))
    timestamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    ext = "md" if fmt == "markdown" else fmt
    path = DATA_DIR / f"gl-sdk-pr-report-{start}-to-{end}-{timestamp}.{ext}"

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if fmt == "markdown":
        content = payload.get("markdown")
        if not isinstance(content, str):
            raise ValueError("markdown content is required")
        path.write_text(content + "\n", encoding="utf-8")
    elif fmt == "json":
        content = {
            "saved_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "meta": meta,
            "summary": payload.get("summary"),
            "done_prs": prs,
            "wip_prs": wip_prs,
        }
        path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    else:
        path.write_text(csv_text(prs + wip_prs), encoding="utf-8")

    return {"path": str(path), "count": len(prs) + len(wip_prs), "format": fmt}


class Handler(BaseHTTPRequestHandler):
    server_version = "PRReportUI/1.0"

    def do_GET(self) -> None:  # noqa: N802 - stdlib API
        parsed = urlparse(self.path)
        if parsed.path == "/":
            html_response(self)
        elif parsed.path == "/api/config":
            base_branches = read_base_branches()
            json_response(
                self,
                HTTPStatus.OK,
                {
                    "repo": DEFAULT_REPO,
                    "base": base_branches[0],
                    "bases": base_branches,
                    "base_branches": base_branches,
                    "base_branches_file": str(BASE_BRANCHES_FILE),
                    "authors": read_authors(),
                    "authors_file": str(AUTHORS_FILE),
                },
            )
        else:
            json_response(self, HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802 - stdlib API
        parsed = urlparse(self.path)
        try:
            payload = read_json_body(self)
            if parsed.path == "/api/report":
                json_response(self, HTTPStatus.OK, compile_report(payload))
            elif parsed.path == "/api/save":
                json_response(self, HTTPStatus.OK, save_report(payload))
            elif parsed.path == "/api/authors":
                json_response(self, HTTPStatus.OK, save_authors(payload))
            elif parsed.path == "/api/base-branches":
                json_response(self, HTTPStatus.OK, save_base_branches(payload))
            else:
                json_response(self, HTTPStatus.NOT_FOUND, {"error": "not found"})
        except ValueError as exc:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except subprocess.TimeoutExpired:
            json_response(self, HTTPStatus.GATEWAY_TIMEOUT, {"error": "report script timed out"})
        except Exception as exc:  # noqa: BLE001 - local tool should return structured errors
            json_response(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), format % args))


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Run the local gl-sdk PR report UI")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Serving Team Status Reporter at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
