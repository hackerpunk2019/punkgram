"""Sticky menu event loop — Telethon loop affinity."""

from __future__ import annotations

import asyncio

from cli import runners


def setup_function():
    runners.set_client_keepalive(False)
    runners.close_menu_loop()


def teardown_function():
    runners.set_client_keepalive(False)
    runners.close_menu_loop()


def test_run_async_cli_completes():
    runners.set_client_keepalive(False)

    async def _one():
        return 42

    assert runners.run_async(_one()) == 42


def test_run_async_keepalive_reuses_loop():
    runners.set_client_keepalive(True)

    async def _one():
        return asyncio.get_running_loop()

    loop_a = runners.run_async(_one())
    loop_b = runners.run_async(_one())
    assert loop_a is loop_b
    assert not loop_a.is_closed()
    runners.close_menu_loop()
    assert loop_a.is_closed()
