"""Unit tests for ui SCAN/REPORT phases — no Telethon."""

from __future__ import annotations

import ui


def setup_function():
    ui.scan_end()
    ui._test_scroll_lines = 0
    ui._case_ctx["active"] = False
    ui._case_ctx["index"] = 0


def test_phase_idle_default():
    assert ui.get_phase() == ui.Phase.IDLE


def test_scan_begin_sets_scan_phase():
    ui.scan_begin("Profile")
    assert ui.get_phase() == ui.Phase.SCAN
    ui.scan_end()
    assert ui.get_phase() == ui.Phase.IDLE


def test_progress_aliases_scan_update():
    ui.scan_begin("base")
    before = ui._test_scroll_lines
    ui.progress("still scanning")
    ui.step(2, 6, "Members")
    assert ui.get_phase() == ui.Phase.SCAN
    # Status updates must not flood scroll counter
    assert ui._test_scroll_lines == before
    ui.scan_end()


def test_scan_log_does_not_increment_scroll():
    ui.scan_begin("Members")
    before = ui._test_scroll_lines
    ui.scan_log("FloodWait 30s — skip")
    ui.scan_log("Fetching administrators…")
    assert ui._test_scroll_lines == before
    assert ui.get_phase() == ui.Phase.SCAN
    ui.scan_end()


def test_info_quiet_during_scan():
    ui.scan_begin("Intel")
    before = ui._test_scroll_lines
    ui.info("dim note during scan")
    ui.tip("tip during scan")
    assert ui._test_scroll_lines == before
    ui.scan_end()


def test_report_begin_ends_scan():
    ui.scan_begin("Profile")
    assert ui.get_phase() == ui.Phase.SCAN
    ui.report_begin("Profile card", kind="profile")
    assert ui.get_phase() == ui.Phase.REPORT
    ui.report_end()
    assert ui.get_phase() == ui.Phase.IDLE


def test_scan_end_before_report_is_idempotent():
    ui.scan_begin("Track")
    ui.scan_end()
    assert ui.get_phase() == ui.Phase.IDLE
    ui.report_begin("Fingerprint", kind="track")
    assert ui.get_phase() == ui.Phase.REPORT
    ui.report_end()
