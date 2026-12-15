"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Shared CLI helpers (target resolution + investigation error wrapper).
"""

from __future__ import annotations

import click

import i18n
import ui


def resolve_target(target: str | None) -> str:
    """Resolve CLI/menu target through the input gate — invalid → no search."""
    from modules.input_gate import InputRejected, require_target

    if target:
        try:
            return require_target(target)
        except InputRejected as e:
            ui.err(str(e))
            raise click.ClickException(i18n.t("input_abort_search")) from e

    ui.section(i18n.t("act_target"), i18n.t("insert_subject"))
    gated = ui.prompt_target_gated()
    if not gated:
        raise click.ClickException(i18n.t("input_abort_search"))
    return gated


def _safe_run_investigation(label: str, runner) -> bool:
    """Run an investigation callback; catch input/runtime errors without crash."""
    from modules.input_gate import InputRejected

    try:
        runner()
        return True
    except InputRejected as e:
        ui.err(i18n.t("input_blocked", detail=str(e)))
        return False
    except click.ClickException as e:
        ui.err(str(e))
        return False
    except KeyboardInterrupt:
        ui.warn(i18n.t("input_interrupted"))
        return False
    except Exception as e:
        ui.err(i18n.t("error", e=f"{type(e).__name__}: {e}"))
        ui.tip(i18n.t("input_recover_tip"))
        return False
