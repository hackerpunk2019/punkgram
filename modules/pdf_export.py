"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

PDF dossier export (Pro base) — self-contained, no Telethon.
Uses fpdf2 when available; otherwise writes a minimal PDF via pure Python.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def _plain(text: str) -> str:
    """Strip markdown-ish markers for PDF body."""
    t = text or ""
    t = re.sub(r"[#*_`]+", "", t)
    t = t.replace("\r\n", "\n")
    return t


def export_dossier_pdf(
    dossier_md: str | Path,
    dest: str | Path | None = None,
    *,
    title: str = "PunkGram dossier",
    meta: dict[str, Any] | None = None,
) -> Path:
    """Convert dossier.md (+ optional meta) to PDF next to the markdown file."""
    md_path = Path(dossier_md)
    if not md_path.is_file():
        raise FileNotFoundError(str(md_path))
    out = Path(dest) if dest else md_path.with_suffix(".pdf")
    body = _plain(md_path.read_text(encoding="utf-8", errors="replace"))
    header_lines = [title, "HackerPunk Lab — authorized OSINT / lab use only"]
    if meta:
        if meta.get("target"):
            header_lines.append(f"Target: {meta['target']}")
        if meta.get("created_at"):
            header_lines.append(f"Created: {meta['created_at']}")
        if meta.get("forward_chain_channels") is not None:
            header_lines.append(
                f"Forward-chain channels: {meta['forward_chain_channels']}"
            )

    try:
        from fpdf import FPDF  # type: ignore

        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 14)
        for line in header_lines:
            pdf.multi_cell(0, 8, line.encode("latin-1", "replace").decode("latin-1"))
        pdf.ln(4)
        pdf.set_font("Helvetica", size=10)
        for para in body.split("\n"):
            safe = para.encode("latin-1", "replace").decode("latin-1")
            pdf.multi_cell(0, 5, safe or " ")
        pdf.output(str(out))
        return out
    except Exception:
        # Minimal PDF fallback (ASCII Helvetica)
        return _write_minimal_pdf(out, header_lines, body)


def export_stix_lite(
    people: list[dict],
    *,
    dest: str | Path,
    target: str | None = None,
) -> Path:
    """Write a STIX-lite JSON bundle (identity observables) for Pro export."""
    path = Path(dest)
    objects = []
    if target:
        objects.append(
            {
                "type": "identity",
                "id": f"identity--seed-{abs(hash(target)) % 10**12}",
                "name": str(target),
                "identity_class": "organization",
            }
        )
    for p in people or []:
        uid = p.get("id") or p.get("username") or "unknown"
        objects.append(
            {
                "type": "identity",
                "id": f"identity--tg-{uid}",
                "name": (
                    f"@{p['username']}"
                    if p.get("username")
                    else f"{p.get('first_name') or ''} {p.get('last_name') or ''}".strip()
                    or str(uid)
                ),
                "identity_class": "individual",
                "x_punkgram": {
                    "telegram_id": p.get("id"),
                    "username": p.get("username"),
                    "role": p.get("role"),
                    "sources": p.get("sources") or ([p.get("source")] if p.get("source") else []),
                    "membership": p.get("membership"),
                },
            }
        )
    bundle = {
        "type": "bundle",
        "id": f"bundle--punkgram-{abs(hash(str(target))) % 10**12}",
        "objects": objects,
        "x_punkgram_format": "stix-lite-v0",
    }
    path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def _write_minimal_pdf(path: Path, header: list[str], body: str) -> Path:
    """Tiny PDF writer — enough for lab dossiers without extra deps."""

    def esc(s: str) -> str:
        return (
            s.encode("latin-1", "replace")
            .decode("latin-1")
            .replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )

    lines = header + [""] + body.split("\n")
    # PDF text objects — simple top-down layout
    content_parts = ["BT", "/F1 10 Tf", "50 780 Td", "12 TL"]
    first = True
    for line in lines[:200]:
        safe = esc(line[:110])
        if first:
            content_parts.append(f"({safe}) Tj")
            first = False
        else:
            content_parts.append("T*")
            content_parts.append(f"({safe}) Tj")
    content_parts.append("ET")
    stream = "\n".join(content_parts).encode("latin-1", "replace")

    objs: list[bytes] = []
    objs.append(b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n")
    objs.append(b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n")
    objs.append(
        b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>endobj\n"
    )
    objs.append(
        f"4 0 obj<< /Length {len(stream)} >>stream\n".encode("latin-1")
        + stream
        + b"\nendstream\nendobj\n"
    )
    objs.append(b"5 0 obj<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>endobj\n")

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs)+1}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    path.write_bytes(bytes(out))
    return path
