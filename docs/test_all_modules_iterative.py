#!/usr/bin/env python3
"""Iterative live tests for ALL PunkGram modules + multi-API cybercrime.

Usage:
  python docs/test_all_modules_iterative.py
  python docs/test_all_modules_iterative.py --target '@Team1914_official'
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

OUT = ROOT / "output" / "tests_all_modules"
OUT.mkdir(parents=True, exist_ok=True)


def wait_lock(timeout: float = 60.0) -> bool:
    """Isolated run-sessions no longer share a global lock — just scrub orphans."""
    from client import cleanup_orphan_run_sessions

    n = cleanup_orphan_run_sessions()
    if n:
        print(f"  … cleaned {n} orphan session file(s)")
    return True


async def run_all(target: str) -> dict:
    from client import get_client, start_client, release_session_lock, resolve_entity
    import utils
    from modules.profile import lookup_target, display_profile
    from modules.members import scrape_members, display_members
    from modules.messages import scrape_messages, display_messages
    from modules.media import download_media_from_messages, display_media
    from modules.channel_intel import gather_channel_intel, display_channel_intel
    from modules.people_hunt import gather_people_hunt, display_people_hunt
    from modules.cybercrime import discover_cybercrime, display_cybercrime, is_relevant_hit
    from modules.channel_track import (
        build_fingerprint,
        save_fingerprint,
        list_fingerprints,
        get_fingerprint,
        resolve_tracked,
        display_fingerprint,
    )

    summary = {
        "started_at": datetime.utcnow().isoformat() + "Z",
        "target": target,
        "modules": {},
    }

    if not wait_lock():
        summary["error"] = "session_locked"
        return summary

    client = get_client()
    await start_client(client)
    await utils.init_db()

    async def mod(name, coro_factory):
        print(f"\n══ MODULE {name} ══")
        t0 = time.time()
        entry = {"ok": False, "seconds": 0.0}
        try:
            data = await coro_factory()
            entry["ok"] = True
            entry["result"] = data
        except Exception as e:
            entry["error"] = f"{type(e).__name__}: {e}"
            entry["trace"] = traceback.format_exc()[-800:]
            print(f"  FAIL {entry['error']}")
        entry["seconds"] = round(time.time() - t0, 2)
        summary["modules"][name] = {
            k: v for k, v in entry.items() if k != "result"
        }
        # persist per-module snippet
        payload = {k: v for k, v in entry.items() if k != "trace"}
        (OUT / f"{name}.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, default=str)[:200_000],
            encoding="utf-8",
        )
        print(f"  → ok={entry['ok']}  {entry['seconds']}s")
        return entry

    # 1 PROFILE
    async def _profile():
        ent = await lookup_target(client, target)
        display_profile(ent)
        return {
            "id": ent.get("id"),
            "username": ent.get("username"),
            "title": ent.get("title") or ent.get("first_name"),
            "type": ent.get("type"),
        }

    profile_entry = await mod("profile", _profile)
    resolved_id = None
    try:
        resolved_id = (profile_entry.get("result") or {}).get("id")
    except Exception:
        resolved_id = None

    # 2 MEMBERS
    async def _members():
        rows = await scrape_members(client, target, max_members=20)
        display_members(target, rows, preview=10)
        return {"count": len(rows)}

    await mod("members", _members)

    # 3 MESSAGES
    async def _messages():
        msgs = await scrape_messages(client, target, limit=12)
        display_messages(target, msgs, preview=5)
        return {
            "count": len(msgs),
            "with_media": sum(1 for m in msgs if m.get("has_media")),
        }

    m = await mod("messages", _messages)
    msgs_cache = []
    try:
        # re-scrape small for media with raw
        msgs_cache = await scrape_messages(client, target, limit=15)
    except Exception:
        pass

    # 4 MEDIA
    async def _media():
        entity = await resolve_entity(client, target)
        results = await download_media_from_messages(
            client,
            msgs_cache,
            entity,
            output_dir=None,  # active session media/
            analyze_exif=True,
            max_files=2,
            max_bytes=8 * 1024 * 1024,
            timeout_s=60,
        )
        display_media(target, results, preview=5)
        return {"downloaded": len(results)}

    await mod("media", _media)

    # 5 CHANNEL-INTEL
    async def _intel():
        report = await gather_channel_intel(
            client, target, message_limit=40, linked_member_limit=30
        )
        display_channel_intel(report)
        return {
            "keys": list(report.keys())[:20],
            "posts": len(
                (report.get("message_intel") or {}).get("sample")
                or report.get("posts")
                or []
            ),
        }

    await mod("channel_intel", _intel)

    # 6 PEOPLE-HUNT (skip alphabet — slow)
    async def _people():
        report = await gather_people_hunt(
            client, target, message_limit=40, alphabet=False, enrich=True
        )
        display_people_hunt(report)
        people = report.get("people") or report.get("users") or []
        return {"people": len(people), "notes": (report.get("notes") or [])[:5]}

    await mod("people_hunt", _people)

    # 7 CYBERCRIME multi-API (few packs)
    async def _cyber():
        packs = ["ddos", "hacktivism", "crypto", "fraud"]
        out = {}
        for p in packs:
            print(f"  · cybercrime pack={p}")
            r = await discover_cybercrime(
                client,
                pack=p,
                max_queries=2,
                fingerprint=False,
                use_global=True,
                use_posts=True,
                use_hashtag=True,
                use_web=True,
                use_about=True,
            )
            bad = []
            for ch in r.get("channels") or []:
                qs = ch.get("matched_queries") or [None]
                for pk in ch.get("matched_packs") or [p]:
                    if not any(is_relevant_hit(ch, pk, query=q) for q in qs):
                        bad.append(ch.get("id"))
            out[p] = {
                "kept": len(r.get("channels") or []),
                "noise": r.get("filtered_noise", 0),
                "apis": r.get("apis"),
                "qa_ok": len(bad) == 0,
                "sample": [
                    {
                        "title": c.get("title"),
                        "username": c.get("username"),
                        "sources": c.get("sources"),
                    }
                    for c in (r.get("channels") or [])[:3]
                ],
            }
            display_cybercrime(r)
            await asyncio.sleep(0.8)
        return out

    await mod("cybercrime", _cyber)

    # 8 TRACK (prefer numeric id from profile — survives ResolveUsername FloodWait)
    async def _track():
        track_target = str(resolved_id) if resolved_id else target
        fp = await build_fingerprint(
            client, track_target, message_sample=8, labels=["test"]
        )
        await save_fingerprint(fp, source="test_all_modules")
        display_fingerprint(fp)
        listed = await list_fingerprints()
        cid = fp.get("channel_id")
        shown = await get_fingerprint(cid) if cid else None
        resolved = None
        if cid:
            try:
                resolved = await resolve_tracked(client, cid)
            except Exception as e:
                resolved = {"error": str(e)}
        return {
            "channel_id": cid,
            "username": fp.get("username"),
            "listed": len(listed or []),
            "show_ok": bool(shown),
            "resolve_status": (resolved or {}).get("status") if isinstance(resolved, dict) else None,
            "resolve_error": (resolved or {}).get("error") if isinstance(resolved, dict) else None,
            "used_target": track_target,
        }

    await mod("track", _track)

    # 9 connection sanity
    async def _test():
        me = await client.get_me()
        return {"id": me.id, "username": me.username}

    await mod("test_connection", _test)

    from client import reclaim_session_storage

    try:
        await client.disconnect()
    finally:
        try:
            reclaim_session_storage(compact=True, verbose=True)
        except Exception:
            try:
                release_session_lock()
            except Exception:
                pass

    summary["finished_at"] = datetime.utcnow().isoformat() + "Z"
    ok_n = sum(1 for m in summary["modules"].values() if m.get("ok"))
    summary["passed"] = ok_n
    summary["total"] = len(summary["modules"])
    summary["all_ok"] = ok_n == summary["total"]
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="@Team1914_official")
    args = ap.parse_args()

    print(f"PunkGram iterative ALL-modules test · target={args.target}")
    summary = asyncio.run(run_all(args.target))
    path = OUT / "summary.json"
    path.write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print("\n════ SUMMARY ════")
    for name, m in (summary.get("modules") or {}).items():
        status = "OK" if m.get("ok") else "FAIL"
        err = m.get("error") or ""
        print(f"  {status:4}  {name:16}  {m.get('seconds')}s  {err}")
    print(f"\npassed {summary.get('passed')}/{summary.get('total')}  → {path}")
    return 0 if summary.get("all_ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
