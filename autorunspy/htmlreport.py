"""Self-contained HTML report laid out like the Autoruns list.

One table, one line per entry. Category tabs switch the list, and each
location is a full-width row you can collapse. Row colors match Autoruns:
yellow when the file is missing, pink when the signature was not verified,
red when VirusTotal reported a hit, and gray text when the entry is disabled.
"""

from __future__ import annotations

import html
from urllib.parse import urlparse

from autorunspy import __version__
from autorunspy.model import Entry, Location, Snapshot
from autorunspy.render import (
    RenderOptions,
    _category_visible,
    _counts,
    _hide_empty,
    _location_entries,
    _selected,
)

_CSS = """
:root {
  color-scheme: light;
  --line: #d5d5d5;
  --ink: #1a1a1a;
  --muted: #5e5e5e;
  --yellow: #ffff99;
  --pink: #ffc0cb;
  --red: #ff9b9b;
  --amber: #ffe0b2;
  --location: #e4ecf7;
  font-family: "Segoe UI", "Liberation Sans", Tahoma, sans-serif;
}
* { box-sizing: border-box; }
body { margin: 0; background: #f3f3f3; color: var(--ink); font-size: 12px; }
button, input { font: inherit; color: inherit; }
.app { height: 100vh; display: flex; flex-direction: column; }
.toolbar {
  background: #f6f6f6;
  border-bottom: 1px solid var(--line);
  padding: 8px 12px 0;
}
.titlebar { display: flex; align-items: baseline; gap: 12px; }
.titlebar h1 { font-size: 16px; margin: 0; font-weight: 650; }
.titlebar .source { color: var(--muted); }
.warning {
  margin: 6px 0 0;
  padding: 4px 8px;
  background: #fff8dc;
  border: 1px solid #e0c36a;
}
.controls {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 14px;
  align-items: center;
  margin: 8px 0;
}
.controls input[type="search"] {
  width: min(420px, 60vw);
  padding: 3px 8px;
  border: 1px solid #b5b5b5;
  background: #fff;
}
.controls button, .tabs button {
  border: 1px solid #b0b0b0;
  background: #efefef;
  padding: 3px 10px;
  cursor: pointer;
}
.controls button:hover, .tabs button:hover { background: #e2e2e2; }
.legend { display: flex; flex-wrap: wrap; gap: 8px 14px; margin: 0 0 6px; color: var(--muted); }
.legend i {
  display: inline-block;
  width: 11px;
  height: 11px;
  border: 1px solid #b0b0b0;
  margin-right: 4px;
  vertical-align: -1px;
}
.swatch.missing { background: var(--yellow); }
.swatch.unverified { background: var(--pink); }
.swatch.vt { background: var(--red); }
.swatch.disabled { background: #fff; box-shadow: inset 0 0 0 3px #9a9a9a; }
.swatch.incomplete { background: var(--amber); }
.tabs { display: flex; flex-wrap: wrap; gap: 2px; align-items: flex-end; }
.tabs button {
  border-bottom: none;
  background: #e4e4e4;
  padding: 5px 10px 4px;
}
.tabs button .n { margin-left: 6px; color: var(--muted); }
.tabs button.active { background: #fff; font-weight: 650; position: relative; top: 1px; }
.scroller { flex: 1; overflow: auto; background: #fff; }
table.grid {
  width: 100%;
  min-width: 1100px;
  border-collapse: collapse;
  table-layout: fixed;
}
col.check { width: 28px; }
col.entry { width: 16%; }
col.desc { width: 14%; }
col.pub { width: 16%; }
col.path { width: 30%; }
col.time { width: 168px; }
col.vt { width: 72px; }
thead th {
  position: sticky;
  top: 0;
  z-index: 2;
  height: 24px;
  padding: 0 8px;
  background: #f5f5f5;
  border-bottom: 1px solid #c8c8c8;
  font-weight: 650;
  text-align: left;
  white-space: nowrap;
}
tbody.is-hidden { display: none; }
tr.is-hidden { display: none; }
td {
  height: 22px;
  padding: 0 8px;
  border-bottom: 1px solid #ececec;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  vertical-align: middle;
  line-height: 22px;
}
td + td, th + th { border-left: 1px solid #f0f0f0; }
tr.band td {
  height: 26px;
  background: #efefef;
  font-weight: 700;
  border-bottom: 1px solid #d0d0d0;
}
tr.location { cursor: pointer; }
tr.location td {
  height: 24px;
  background: var(--location);
  font-weight: 650;
  border-bottom: 1px solid #d3deee;
}
tr.location:hover td { background: #d7e4f6; }
tr.location.empty { cursor: default; }
tr.location.empty td { font-weight: 500; color: #555; }
tr.location .twist {
  display: inline-block;
  width: 14px;
  color: #333;
  font-size: 9px;
}
tr.location .twist::before { content: "▼"; }
tr.location.collapsed .twist::before { content: "▶"; }
tr.location.empty .twist::before { content: ""; }
tr.location .count, tr.band .count, tr.location .when {
  margin-left: 10px;
  color: var(--muted);
  font-weight: 500;
}
tr.entry.verified td { background: #fff; }
tr.entry.missing td { background: var(--yellow); }
tr.entry.unverified td, tr.entry.nosigner td { background: var(--pink); }
tr.entry.vt td { background: var(--red); }
tr.entry.incomplete td { background: var(--amber); }
tr.entry.disabled td { color: #6d6d6d; }
tr.entry:hover td { outline: 1px solid #8eb4dc; outline-offset: -1px; }
td.check { text-align: center; padding: 0; }
a { color: #0b57d0; }
.box {
  display: inline-block;
  width: 12px;
  height: 12px;
  border: 1px solid #666;
  background: #fff;
  vertical-align: -1px;
  position: relative;
}
.box.on::after {
  content: "";
  position: absolute;
  left: 3px;
  top: 0;
  width: 3px;
  height: 7px;
  border: solid #1a1a1a;
  border-width: 0 2px 2px 0;
  transform: rotate(45deg);
}
.status {
  border-top: 1px solid var(--line);
  background: #f6f6f6;
  padding: 3px 12px;
  display: flex;
  justify-content: space-between;
  gap: 12px;
}
.empty-note { padding: 16px; color: var(--muted); }
"""

_SCRIPT = """
(function () {
  var body = document.body;
  var filter = document.getElementById("filter");
  var hideEmpty = document.getElementById("hide-empty");
  var hideMs = document.getElementById("hide-ms");
  var shown = document.getElementById("shown");
  body.dataset.view = "everything";

  function apply() {
    var view = body.dataset.view || "everything";
    var query = (filter.value || "").trim().toLowerCase();
    var skipEmpty = hideEmpty.checked;
    var skipMs = hideMs.checked;
    var visibleEntries = 0;
    document.querySelectorAll("tbody.category").forEach(function (group) {
      var tabOk = view === "everything" || group.id === view;
      var visibleLocs = 0;
      group.querySelectorAll("tr.location").forEach(function (loc) {
        var locId = loc.getAttribute("data-loc");
        var locText = (loc.getAttribute("data-search") || "").toLowerCase();
        var locMatch = query && locText.indexOf(query) !== -1;
        var rows = group.querySelectorAll('tr.entry[data-loc="' + locId + '"]');
        var matched = 0;
        var folded = loc.classList.contains("collapsed");
        rows.forEach(function (row) {
          var microsoft = row.getAttribute("data-microsoft") === "1";
          var text = (row.getAttribute("data-search") || "").toLowerCase();
          var match = !query || locMatch || text.indexOf(query) !== -1;
          var keep = match && !(skipMs && microsoft);
          if (keep) matched += 1;
          row.classList.toggle("is-hidden", !(tabOk && keep && !folded));
        });
        var isEmpty = rows.length === 0;
        var hideLoc = !tabOk || (isEmpty ? (skipEmpty || (query && !locMatch)) : matched === 0);
        loc.classList.toggle("is-hidden", hideLoc);
        if (!hideLoc) {
          visibleLocs += 1;
          if (!folded) visibleEntries += matched;
        }
      });
      group.classList.toggle("is-hidden", !tabOk || visibleLocs === 0);
    });
    shown.textContent = String(visibleEntries);
  }

  document.querySelectorAll("tr.location").forEach(function (loc) {
    loc.addEventListener("click", function () {
      if (loc.classList.contains("empty")) return;
      loc.classList.toggle("collapsed");
      apply();
    });
  });

  document.querySelectorAll(".tabs button").forEach(function (button) {
    button.addEventListener("click", function () {
      body.dataset.view = button.getAttribute("data-tab");
      document.querySelectorAll(".tabs button").forEach(function (other) {
        var active = other === button;
        other.classList.toggle("active", active);
        other.setAttribute("aria-selected", active ? "true" : "false");
      });
      apply();
      document.querySelector(".scroller").scrollTop = 0;
    });
  });

  filter.addEventListener("input", apply);
  hideEmpty.addEventListener("change", apply);
  hideMs.addEventListener("change", apply);
  document.getElementById("expand").addEventListener("click", function () {
    document.querySelectorAll("tr.location").forEach(function (loc) {
      loc.classList.remove("collapsed");
    });
    apply();
  });
  document.getElementById("collapse").addEventListener("click", function () {
    document.querySelectorAll("tr.location:not(.empty)").forEach(function (loc) {
      loc.classList.add("collapsed");
    });
    apply();
  });
  document.addEventListener("keydown", function (event) {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "f") {
      event.preventDefault();
      filter.focus();
      filter.select();
    }
  });
  apply();
})();
"""


def render_html(snapshot: Snapshot, options: RenderOptions) -> str:
    selected = list(_selected(snapshot, options))
    counts = _counts(snapshot)
    bodies: list[str] = []
    tabs: list[str] = []
    rendered_entries = 0
    for index, category in enumerate(snapshot.categories):
        if not _category_visible(category.name, selected, options):
            continue
        rows: list[str] = []
        entry_count = 0
        for loc_index, location in enumerate(category.locations):
            entries = _location_entries(category, location, selected, options)
            if options.highlights_only:
                entries = [entry for entry in entries if entry.review_reason()]
            if not entries and (_hide_empty(options) or options.highlights_only):
                continue
            entry_count += len(entries)
            rows.append(_location_row(location, entries, loc_index))
            rows.extend(_entry_row(entry, loc_index) for entry in entries)
        if not rows:
            continue
        rendered_entries += entry_count
        section_id = f"cat-{index}"
        tabs.append(_tab_button(section_id, category.name, entry_count, active=False))
        bodies.append(
            f'<tbody class="category" id="{section_id}">'
            f'<tr class="band"><td colspan="7">{_esc(category.name)}'
            f'<span class="count">{entry_count}</span></td></tr>'
            f"{''.join(rows)}</tbody>"
        )

    if not bodies:
        bodies.append(
            '<tbody><tr><td class="empty-note" colspan="7">No entries match this view.</td></tr></tbody>'
        )
    tabs.insert(0, _tab_button("everything", "Everything", rendered_entries, active=True))

    source = snapshot.source.rsplit("/", 1)[-1]
    warnings = "".join(f'<p class="warning">{_esc(warning)}</p>' for warning in snapshot.warnings)
    hide_empty_checked = " checked" if options.entries_only else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(snapshot.product)} — {_esc(source)}</title>
<style>{_CSS}</style>
</head>
<body>
<div class="app">
  <header class="toolbar">
    <div class="titlebar">
      <h1>{_esc(snapshot.product)}</h1>
      <div class="source">{_esc(source)}</div>
    </div>
    {warnings}
    <div class="controls">
      <input id="filter" type="search" placeholder="Filter entries, paths, publishers…" aria-label="Filter">
      <label><input id="hide-empty" type="checkbox"{hide_empty_checked}> Hide empty locations</label>
      <label><input id="hide-ms" type="checkbox"> Hide Microsoft entries</label>
      <button type="button" id="expand">Expand all</button>
      <button type="button" id="collapse">Collapse all</button>
    </div>
    <div class="legend">
      <span><i class="swatch missing"></i>File not found</span>
      <span><i class="swatch unverified"></i>Not verified</span>
      <span><i class="swatch vt"></i>VirusTotal hit</span>
      <span><i class="swatch disabled"></i>Disabled</span>
      <span><i class="swatch incomplete"></i>Cut off in the snapshot</span>
    </div>
    <nav class="tabs" role="tablist">{''.join(tabs)}</nav>
  </header>
  <div class="scroller">
    <table class="grid">
      <colgroup>
        <col class="check"><col class="entry"><col class="desc">
        <col class="pub"><col class="path"><col class="time"><col class="vt">
      </colgroup>
      <thead>
        <tr>
          <th></th>
          <th>Autorun entry</th>
          <th>Description</th>
          <th>Publisher</th>
          <th>Image path</th>
          <th>Timestamp</th>
          <th>VirusTotal</th>
        </tr>
      </thead>
      {''.join(bodies)}
    </table>
  </div>
  <footer class="status">
    <span>
      <span id="shown">{rendered_entries}</span> shown
      · {counts["entries"]} entries
      · {counts["not_verified"]} not verified
      · {counts["file_not_found"]} file not found
      · {counts["disabled"]} disabled
      · {counts["incomplete"]} incomplete
    </span>
    <span>autorunspy {_esc(__version__)}</span>
  </footer>
</div>
<script>{_SCRIPT}</script>
</body>
</html>
"""


def _tab_button(tab_id: str, label: str, count: int, active: bool) -> str:
    selected = "true" if active else "false"
    css = ' class="active"' if active else ""
    return (
        f'<button type="button" role="tab" data-tab="{_esc(tab_id)}" '
        f'aria-selected="{selected}"{css}>'
        f"{_esc(label)}<span class=\"n\">{count}</span></button>"
    )


def _location_row(location: Location, entries: list[Entry], loc_index: int) -> str:
    empty = " empty" if not entries else ""
    if not entries:
        label = "no entries"
    elif len(entries) == 1:
        label = "1 entry"
    else:
        label = f"{len(entries)} entries"
    when = f'<span class="when">{_esc(location.timestamp)}</span>' if location.timestamp else ""
    search = _attr(location.name)
    return (
        f'<tr class="location{empty}" data-loc="{loc_index}" data-search="{search}">'
        f'<td colspan="7"><span class="twist"></span>{_esc(location.name)}'
        f'<span class="count">{label}</span>{when}</td></tr>'
    )


def _entry_row(entry: Entry, loc_index: int) -> str:
    publisher = entry.publisher or entry.company
    image = entry.image_path
    launch = entry.launch_string
    hover = image
    if launch and launch not in {image, entry.name}:
        hover = f"{image}  |  {launch}" if image else launch
    if entry.key_name and entry.key_name not in {entry.name, ",", ""}:
        hover = f"{entry.name}  |  value {entry.key_name}  |  {hover}".strip(" |")
    checkbox = '<span class="box on" title="Enabled"></span>'
    if entry.disabled:
        checkbox = '<span class="box" title="Disabled"></span>'
    microsoft = "1" if _is_microsoft(entry) else "0"
    search = _attr(
        " ".join(
            part
            for part in (
                entry.name,
                entry.description,
                publisher,
                entry.image_path,
                entry.launch_string,
                entry.key_name,
                entry.company,
            )
            if part
        )
    )
    return (
        f'<tr class="{_row_class(entry)}" data-loc="{loc_index}" '
        f'data-microsoft="{microsoft}" data-search="{search}">'
        f'<td class="check">{checkbox}</td>'
        f'<td title="{_attr(entry.name)}">{_esc(entry.name)}</td>'
        f'<td title="{_attr(entry.description)}">{_esc(entry.description)}</td>'
        f'<td title="{_attr(publisher)}">{_esc(publisher)}</td>'
        f'<td title="{_attr(hover)}">{_esc(image)}</td>'
        f'<td title="{_attr(entry.timestamp or "")}">{_esc(entry.timestamp or "")}</td>'
        f"<td>{_vt_html(entry)}</td>"
        "</tr>"
    )


def _row_class(entry: Entry) -> str:
    if _vt_hit(entry):
        kind = "vt"
    elif entry.file_not_found:
        kind = "missing"
    elif entry.incomplete:
        kind = "incomplete"
    elif entry.signer_status == "not verified":
        kind = "unverified"
    elif entry.signer_status != "verified":
        kind = "nosigner"
    else:
        kind = "verified"
    if entry.disabled:
        kind += " disabled"
    return f"entry {kind}"


def _vt_hit(entry: Entry) -> bool:
    text = entry.vt_detections.strip()
    if not text or text in {"0", "0/0"}:
        return False
    if text.startswith("0/"):
        return False
    return True


def _vt_html(entry: Entry) -> str:
    label = entry.vt_detections.strip()
    link = entry.vt_permalink.strip()
    if not label and not link:
        return ""
    shown = _esc(label or "report")
    if _safe_http(link):
        return f'<a href="{_esc(link)}">{shown}</a>'
    return shown


def _safe_http(url: str) -> bool:
    if not url:
        return False
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _is_microsoft(entry: Entry) -> bool:
    if entry.signer_status != "verified":
        return False
    blob = f"{entry.publisher} {entry.company}".lower()
    return "microsoft" in blob


def _esc(value: str) -> str:
    return html.escape(value, quote=True)


def _attr(value: str) -> str:
    return html.escape(value, quote=True)
