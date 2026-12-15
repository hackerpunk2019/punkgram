"""Unit tests for PDF export + forward-chain graph edges."""

from __future__ import annotations

from pathlib import Path

from modules.graph_export import graph_from_people_hunt
from modules.pdf_export import export_dossier_pdf, export_stix_lite


def test_forward_chain_edges(tmp_path: Path):
    report = {
        "queried_target": "@seedchan",
        "channel": {"id": 111, "title": "Seed", "username": "seedchan", "broadcast": True},
        "people": [],
        "forwards": {
            "forwards_found": 3,
            "messages_checked": 10,
            "channels": [
                {
                    "id": 222,
                    "title": "Affiliate",
                    "username": "affil",
                    "forward_count": 3,
                }
            ],
        },
    }
    g = graph_from_people_hunt(report)
    assert g["stats"]["forward_chain_channels"] == 1
    assert g["forward_chain"]["channels"][0]["forward_count"] == 3
    rels = {e["relation"] for e in g["edges"]}
    assert "forward_chain" in rels
    assert "forward_from" in rels


def test_pdf_and_stix(tmp_path: Path):
    md = tmp_path / "dossier.md"
    md.write_text("# Case\n\nTarget @demo\n\n- finding one\n", encoding="utf-8")
    pdf = export_dossier_pdf(md, title="Test dossier", meta={"target": "@demo"})
    assert pdf.exists()
    assert pdf.stat().st_size > 50
    assert pdf.read_bytes()[:4] == b"%PDF"

    stix = export_stix_lite(
        [{"id": 1, "username": "alice", "role": "user", "sources": ["mention"]}],
        dest=tmp_path / "stix.json",
        target="@demo",
    )
    assert stix.exists()
    data = stix.read_text(encoding="utf-8")
    assert "identity--tg-1" in data
    assert "stix-lite" in data
