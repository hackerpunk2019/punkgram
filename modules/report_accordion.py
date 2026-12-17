"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

HTML accordion viewer for numbered case reports (REPORT 1 / 2 / 3…).
Open in a browser — each report is a collapsible <details> panel.
"""
from __future__ import annotations

import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any


def _esc(x: Any) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def _file_href(path: Path) -> str:
    """Absolute file:// URI (relative paths cannot become URIs)."""
    try:
        return path.expanduser().resolve().as_uri()
    except Exception:
        return html.escape(str(path.resolve() if path.exists() else path))


def _kv_table(rows: list[tuple[str, Any]]) -> str:
    cells = []
    for k, v in rows:
        if v is None or v == "":
            continue
        cells.append(
            f"<tr><th>{_esc(k)}</th><td><pre>{_esc(v)}</pre></td></tr>"
        )
    if not cells:
        return ""
    return (
        '<table class="kv"><tbody>'
        + "".join(cells)
        + "</tbody></table>"
    )


def _json_preview(data: Any, *, max_chars: int = 12000) -> str:
    try:
        text = json.dumps(data, indent=2, ensure_ascii=False, default=str)
    except Exception:
        text = str(data)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n… [truncated]"
    return f'<pre class="json">{_esc(text)}</pre>'


def _is_graph_html(path: Path) -> bool:
    name = path.name.lower()
    return path.suffix.lower() == ".html" and (
        "graph" in name or name.endswith("_graph.html")
    )


def _graph_block(path: Path) -> str:
    """Prominent graph opener + iframe preview at end of a report tab."""
    href = _file_href(path)
    return f"""
<section class="graph-block">
  <div class="graph-head">
    <strong>Interactive graph</strong>
    <a class="graph-btn" href="{href}" target="_blank" rel="noopener">Open graph ↗</a>
  </div>
  <p class="muted">{_esc(path.name)}</p>
  <iframe class="graph-frame" src="{href}" title="{_esc(path.name)}" loading="lazy"></iframe>
</section>
"""


def _graphs_for_report(
    *,
    kind: str,
    n: int,
    artifacts: dict,
    case_dir: Path,
    art_paths: list[Path],
) -> list[Path]:
    """Collect graph HTML files related to this report (not mid-body dumps)."""
    kind_graphs = {
        "intel": ["graph_intel"],
        "people": ["graph", "graph_people"],
        "chain": ["graph"],
        "watch": ["graph"],
        "watchlist": ["graph"],
    }
    out: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        if not p or not p.exists():
            return
        if not _is_graph_html(p) and p.suffix.lower() != ".html":
            # allow explicit graph artifact even if name lacks "graph"
            if "graph" not in str(p).lower():
                return
        key = str(p.resolve())
        if key in seen:
            return
        seen.add(key)
        out.append(p.resolve())

    for key in kind_graphs.get(kind, []):
        raw = artifacts.get(key)
        if raw:
            _add(Path(str(raw)))

    # Sibling *_graph.html next to JSON artifacts used in this tab
    for p in art_paths:
        if not p.exists():
            continue
        _add(p.with_name(f"{p.stem}_graph.html"))

    # Numbered case files: 03_*_graph.html
    if case_dir.is_dir():
        for p in sorted(case_dir.glob(f"{n:02d}_*graph*.html")):
            _add(p)
        for p in sorted(case_dir.glob(f"*{n:02d}*graph*.html")):
            _add(p)

    # Explicit graph keys on any report if only one report matches kind
    if kind in ("people", "intel", "chain") and not out:
        for key, raw in artifacts.items():
            if raw and "graph" in key.lower():
                _add(Path(str(raw)))

    return out


def _section_from_artifact(kind: str, path: Path) -> str:
    if not path.exists():
        return f"<p class='muted'>Missing file: {_esc(path)}</p>"
    suffix = path.suffix.lower()
    if suffix == ".html":
        # Graphs are rendered at tab end — skip here
        if _is_graph_html(path):
            return ""
        return (
            f"<p><a href='{_file_href(path)}' target='_blank' rel='noopener'>"
            f"Open HTML artifact → {_esc(path.name)}</a></p>"
        )
    if suffix == ".md":
        try:
            body = path.read_text(encoding="utf-8")
        except Exception as e:
            return f"<p class='err'>{_esc(e)}</p>"
        return f"<pre class='md'>{_esc(body[:20000])}</pre>"
    if suffix != ".json":
        return f"<p><a href='{_file_href(path)}'>{_esc(path.name)}</a></p>"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return f"<p class='err'>{_esc(e)}</p>"

    bits: list[str] = []
    if isinstance(data, dict):
        summary_rows: list[tuple[str, Any]] = []
        for key in (
            "queried_target",
            "entity_type",
            "id",
            "title",
            "username",
            "pack",
            "people_found",
            "membership",
        ):
            if key in data and data[key] not in (None, "", []):
                summary_rows.append((key, data[key]))
        ch = data.get("channel") if isinstance(data.get("channel"), dict) else None
        if ch:
            for key in ("id", "title", "username", "megagroup", "broadcast"):
                if ch.get(key) is not None:
                    summary_rows.append((f"channel.{key}", ch.get(key)))
        people = data.get("people")
        if isinstance(people, list):
            summary_rows.append(("people", len(people)))
        members = data.get("members") if isinstance(data.get("members"), list) else None
        if members is None and isinstance(data, list):
            summary_rows.append(("rows", len(data)))
        if summary_rows:
            bits.append("<h4>Summary</h4>")
            bits.append(_kv_table(summary_rows))
        if isinstance(people, list) and people:
            bits.append(f"<h4>People ({len(people)})</h4>")
            rows = []
            for p in people[:80]:
                if not isinstance(p, dict):
                    continue
                uid = p.get("id") or ""
                un = p.get("username") or "-"
                role = p.get("role") or "-"
                conf = p.get("confidence") or p.get("membership") or "-"
                name = f"{p.get('first_name') or ''} {p.get('last_name') or ''}".strip() or "-"
                rows.append(
                    "<tr>"
                    f"<td>{_esc(uid)}</td>"
                    f"<td>@{_esc(un) if un != '-' else '-'}</td>"
                    f"<td>{_esc(name)}</td>"
                    f"<td>{_esc(role)}</td>"
                    f"<td>{_esc(conf)}</td>"
                    "</tr>"
                )
            bits.append(
                "<table class='grid'><thead><tr>"
                "<th>id</th><th>@</th><th>name</th><th>role</th><th>conf</th>"
                "</tr></thead><tbody>"
                + "".join(rows)
                + "</tbody></table>"
            )
            if len(people) > 80:
                bits.append(f"<p class='muted'>… +{len(people) - 80} more in JSON</p>")
        bits.append("<details class='inner'><summary>Raw JSON</summary>")
        bits.append(_json_preview(data))
        bits.append("</details>")
    else:
        bits.append(_json_preview(data))
    return "\n".join(bits)


def build_accordion_html(
    *,
    title: str,
    target: str,
    case_dir: str | Path,
    reports: list[dict],
    artifacts: dict | None = None,
) -> str:
    """Build a self-contained HTML page with collapsible REPORT panels."""
    case_dir = Path(case_dir)
    artifacts = artifacts or {}
    generated = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")

    # Map report kind → likely artifact keys (graphs handled at tab end)
    kind_to_keys = {
        "profile": ["profile"],
        "members": ["members"],
        "intel": ["channel_intel"],
        "people": ["people_hunt", "people"],
        "messages": ["messages"],
        "media": ["media"],
        "track": ["track"],
        "geo": ["geo_intel"],
        "cybercrime": ["cybercrime"],
        "watchlist": ["watchlist", "watch_hunt"],
        "chain": ["dossier_md", "chain_report"],
        "pivot": ["pivot"],
    }

    panels: list[str] = []
    used_graphs: set[str] = set()
    for i, rep in enumerate(reports):
        n = int(rep.get("n") or (i + 1))
        rtitle = rep.get("title") or f"REPORT {n}"
        subtitle = rep.get("subtitle") or ""
        kind = (rep.get("kind") or "").lower()
        explain = rep.get("explain") or ""
        relate = rep.get("relate") or ""
        border = rep.get("border") or "#22c55e"
        open_attr = " open" if n == 1 else ""

        body_parts: list[str] = []
        if explain:
            body_parts.append(
                f"<div class='meta'><strong>Content</strong><p>{_esc(explain)}</p></div>"
            )
        if relate:
            body_parts.append(
                f"<div class='meta'><strong>Links</strong><p>→ {_esc(relate)}</p></div>"
            )

        body_text = (rep.get("body_text") or "").strip()
        if body_text:
            body_parts.append("<h4>Terminal body</h4>")
            body_parts.append(f'<pre class="term">{_esc(body_text[:40000])}</pre>')

        # Prefer explicit artifact path on the report entry
        art_paths: list[Path] = []
        for key in rep.get("artifacts") or []:
            p = Path(str(key))
            if not p.is_absolute():
                p = case_dir / p
            art_paths.append(p)
        if not art_paths:
            for key in kind_to_keys.get(kind, []):
                raw = artifacts.get(key)
                if raw:
                    art_paths.append(Path(str(raw)))
        # Fallback: numbered files in case dir (skip graph html — end of tab)
        if not art_paths and case_dir.is_dir():
            for p in sorted(case_dir.glob(f"{n:02d}_*")):
                if _is_graph_html(p):
                    continue
                art_paths.append(p)
            for p in sorted(case_dir.glob(f"0{n}_*")):
                if p not in art_paths and not _is_graph_html(p):
                    art_paths.append(p)

        seen: set[str] = set()
        for p in art_paths:
            if _is_graph_html(p):
                continue
            key = str(p.resolve()) if p.exists() else str(p)
            if key in seen:
                continue
            seen.add(key)
            section = _section_from_artifact(kind, p)
            if not section:
                continue
            body_parts.append(f"<h4>{_esc(p.name)}</h4>")
            body_parts.append(section)

        # Graphs always at the end of the tab
        graphs = _graphs_for_report(
            kind=kind, n=n, artifacts=artifacts, case_dir=case_dir, art_paths=art_paths
        )
        for gp in graphs:
            used_graphs.add(str(gp.resolve()))
            body_parts.append(_graph_block(gp))

        if not body_parts:
            body_parts.append(
                "<p class='muted'>No artifact linked — open the case folder JSON files.</p>"
            )

        panels.append(
            f"""
<details id="report-{n}" class="report" style="--accent:{_esc(border)}"{open_attr}>
  <summary>
    <span class="badge">REPORT {n}</span>
    <span class="rtitle">{_esc(rtitle)}</span>
    <span class="rsub">{_esc(subtitle)}</span>
  </summary>
  <div class="body">
    {''.join(body_parts)}
  </div>
</details>
"""
        )

    # Extra artifacts not covered (exclude graphs already embedded in tabs)
    extra = []
    for key, raw in artifacts.items():
        if not raw:
            continue
        p = Path(str(raw))
        if not p.exists():
            continue
        if p.suffix.lower() not in {".html", ".md", ".pdf", ".json"}:
            continue
        if str(p.resolve()) in used_graphs or _is_graph_html(p):
            # leftover graphs → still list with open button
            if _is_graph_html(p) and str(p.resolve()) not in used_graphs:
                extra.append(
                    f"<li class='graph-extra'><a class='graph-btn' href='{_file_href(p)}' "
                    f"target='_blank' rel='noopener'>Open graph · {_esc(key)} ↗</a></li>"
                )
            continue
        extra.append(
            f"<li><a href='{_file_href(p)}' target='_blank'>{_esc(key)} — {_esc(p.name)}</a></li>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_esc(title)}</title>
<style>
  :root {{
    color-scheme: dark;
    --bg: #0f1419;
    --panel: #1a2332;
    --text: #e7ecf3;
    --muted: #8b9bb4;
    --line: #2a3548;
    --accent: #22c55e;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 24px;
    font: 14px/1.45 ui-sans-serif, system-ui, sans-serif;
    background: var(--bg); color: var(--text);
    max-width: 980px; margin-inline: auto;
  }}
  h1 {{ font-size: 1.35rem; margin: 0 0 4px; }}
  .sub {{ color: var(--muted); margin-bottom: 20px; }}
  .toolbar {{
    display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px;
  }}
  .toolbar button {{
    background: var(--panel); color: var(--text); border: 1px solid var(--line);
    border-radius: 6px; padding: 6px 12px; cursor: pointer;
  }}
  .toolbar button:hover {{ border-color: var(--accent); }}
  details.report {{
    background: var(--panel);
    border: 1px solid var(--line);
    border-left: 4px solid var(--accent);
    border-radius: 8px;
    margin: 0 0 12px;
    overflow: hidden;
  }}
  details.report > summary {{
    list-style: none; cursor: pointer; padding: 14px 16px;
    display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap;
    user-select: none;
  }}
  details.report > summary::-webkit-details-marker {{ display: none; }}
  details.report > summary::before {{
    content: "▶"; color: var(--accent); font-size: 0.75rem; width: 1rem;
  }}
  details.report[open] > summary::before {{ content: "▼"; }}
  .badge {{
    background: var(--accent); color: #04140a; font-weight: 700;
    padding: 2px 8px; border-radius: 4px; font-size: 0.75rem;
  }}
  .rtitle {{ font-weight: 650; }}
  .rsub {{ color: var(--muted); font-size: 0.9rem; }}
  .body {{ padding: 0 16px 16px; border-top: 1px solid var(--line); }}
  .meta {{ margin: 12px 0; padding: 10px; background: #121a24; border-radius: 6px; }}
  .meta p {{ margin: 6px 0 0; color: var(--muted); }}
  table.kv, table.grid {{
    width: 100%; border-collapse: collapse; margin: 8px 0 14px;
  }}
  table.kv th {{ text-align: left; color: var(--muted); width: 30%; padding: 6px 8px; vertical-align: top; }}
  table.kv td, table.grid td, table.grid th {{
    padding: 6px 8px; border-bottom: 1px solid var(--line); vertical-align: top;
  }}
  table.grid th {{ text-align: left; color: var(--muted); font-weight: 600; }}
  pre {{
    white-space: pre-wrap; word-break: break-word;
    background: #121a24; padding: 10px; border-radius: 6px;
    font-size: 12px; max-height: 420px; overflow: auto;
  }}
  pre.term {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    max-height: 560px;
  }}
  a {{ color: #7dd3fc; }}
  .muted {{ color: var(--muted); }}
  .err {{ color: #f87171; }}
  details.inner {{ margin: 8px 0; }}
  details.inner > summary {{ cursor: pointer; color: var(--muted); }}
  details.report:target,
  details.report.flash {{
    box-shadow: 0 0 0 2px var(--accent);
  }}
  .graph-block {{
    margin-top: 18px;
    padding: 14px;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: #121a24;
  }}
  .graph-head {{
    display: flex; align-items: center; justify-content: space-between;
    gap: 12px; flex-wrap: wrap; margin-bottom: 8px;
  }}
  .graph-btn {{
    display: inline-block;
    background: var(--accent); color: #04140a !important;
    font-weight: 700; text-decoration: none;
    padding: 8px 14px; border-radius: 6px;
  }}
  .graph-btn:hover {{ filter: brightness(1.08); }}
  .graph-frame {{
    width: 100%; height: 420px; border: 1px solid var(--line);
    border-radius: 6px; background: #0b1016;
  }}
  li.graph-extra {{ margin: 8px 0; list-style: none; }}
  footer {{ margin-top: 24px; color: var(--muted); font-size: 12px; }}
  ul.extra {{ padding-left: 18px; }}
</style>
</head>
<body>
  <h1>{_esc(title)}</h1>
  <div class="sub">Target: <strong>{_esc(target)}</strong> · Case: {_esc(case_dir)} · Generated { _esc(generated) }</div>
  <div class="toolbar">
    <button type="button" onclick="document.querySelectorAll('details.report').forEach(d=>d.open=true)">Expand all</button>
    <button type="button" onclick="document.querySelectorAll('details.report').forEach(d=>d.open=false)">Collapse all</button>
  </div>
  {''.join(panels) if panels else '<p class="muted">No numbered reports recorded for this case.</p>'}
  {"<h2>All artifacts</h2><ul class='extra'>" + "".join(extra) + "</ul>" if extra else ""}
  <footer>PunkGram report accordion · open a REPORT tab · graphs are at the bottom of each tab · Open graph ↗</footer>
  <script>
    function openFromHash() {{
      var id = (location.hash || "").replace(/^#/, "");
      if (!id) return;
      var el = document.getElementById(id);
      if (!el) return;
      if (el.tagName === "DETAILS") el.open = true;
      el.classList.add("flash");
      el.scrollIntoView({{ behavior: "smooth", block: "start" }});
      setTimeout(function () {{ el.classList.remove("flash"); }}, 1600);
    }}
    openFromHash();
    window.addEventListener("hashchange", openFromHash);
  </script>
</body>
</html>
"""


def write_case_accordion(
    case_dir: str | Path,
    *,
    target: str = "",
    reports: list[dict] | None = None,
    artifacts: dict | None = None,
    filename: str = "reports_accordion.html",
) -> Path:
    """Write accordion HTML into the case folder; return path."""
    case_dir = Path(case_dir)
    case_dir.mkdir(parents=True, exist_ok=True)
    reports = list(reports or [])
    artifacts = dict(artifacts or {})

    # If no live report list, synthesize from manifest artifacts order
    if not reports:
        man = case_dir / "manifest.json"
        if man.exists():
            try:
                manifest = json.loads(man.read_text(encoding="utf-8"))
                artifacts = {**artifacts, **(manifest.get("artifacts") or {})}
                target = target or str(manifest.get("target") or "")
                order = [
                    ("profile", "PROFILE"),
                    ("members", "MEMBERS"),
                    ("channel_intel", "CHANNEL-INTEL"),
                    ("people_hunt", "PEOPLE-HUNT"),
                    ("people", "PEOPLE"),
                    ("messages", "MESSAGES"),
                    ("media", "MEDIA"),
                    ("track", "TRACK"),
                ]
                n = 0
                for key, title in order:
                    if artifacts.get(key):
                        n += 1
                        kind = (
                            "intel"
                            if key == "channel_intel"
                            else "people"
                            if key in ("people_hunt", "people")
                            else key
                        )
                        reports.append(
                            {
                                "n": n,
                                "title": title,
                                "kind": kind,
                                "subtitle": target,
                                "artifacts": [artifacts[key]],
                            }
                        )
            except Exception:
                pass

    out = case_dir / filename
    html_doc = build_accordion_html(
        title=f"PunkGram · Reports — {target or case_dir.name}",
        target=target or case_dir.name,
        case_dir=case_dir,
        reports=reports,
        artifacts=artifacts,
    )
    out.write_text(html_doc, encoding="utf-8")
    return out.resolve()
