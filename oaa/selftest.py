"""Phase 0 self-test: checks every layer the rest of OAA builds on.

Run standalone with `python -m oaa.selftest`, or inside the app with
`oaa-headless --selftest` (and the GUI's OAA self-test command). Prints a JSON
report and exits non-zero if a required check fails.
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import traceback
from pathlib import Path
from typing import Any, Callable

REPORT_MARKER = "OAA_SELFTEST_JSON:"


def _check(name: str, fn: Callable[[], Any], results: list[dict[str, Any]], required: bool = True) -> None:
    try:
        detail = fn()
        results.append({"check": name, "ok": True, "required": required, "detail": detail})
    except Exception as exc:  # noqa: BLE001 - every failure is reported, not raised
        results.append(
            {
                "check": name,
                "ok": False,
                "required": required,
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(limit=5),
            }
        )


def run(output_dir: str | Path | None = None, require_embedded: bool = False) -> dict[str, Any]:
    from oaa import runtime
    from oaa.blender import bpy_available, probes

    results: list[dict[str, Any]] = []
    workdir = Path(output_dir) if output_dir else Path(tempfile.mkdtemp(prefix="oaa-selftest-"))
    workdir.mkdir(parents=True, exist_ok=True)

    _check("runtime", runtime.info, results)

    def embedded() -> dict[str, Any]:
        core = runtime.core()
        if core is None:
            raise RuntimeError("_oaacore is not available (not running inside an OAA executable)")
        info = core.app_info()
        info["main_thread_call"] = core.run_on_main_thread_check()
        return info

    _check("embedded_core", embedded, results, required=require_embedded)

    def bpy_import() -> str:
        if not bpy_available():
            raise RuntimeError("bpy is not installed in this Python environment")
        return probes.blender_version()

    _check("bpy_import", bpy_import, results)
    _check("blender_render", lambda: probes.render_test_cube(workdir / "selftest_cube.png"), results)
    _check("blender_lineart", probes.lineart_probe, results)

    def mcp_tools() -> list[str]:
        import asyncio

        from mcp import Client

        from oaa.mcp import build_server

        async def _list() -> list[str]:
            async with Client(build_server()) as client:
                listed = await client.list_tools()
                return sorted(t.name for t in listed.tools)

        # Run on a fresh thread so this works whether or not an event loop is running.
        box: dict[str, Any] = {}

        def _target() -> None:
            try:
                box["value"] = asyncio.run(_list())
            except BaseException as exc:  # noqa: BLE001
                box["error"] = exc

        t = threading.Thread(target=_target, name="OAA-selftest-mcp")
        t.start()
        t.join()
        if "error" in box:
            raise box["error"]
        return box["value"]

    _check("mcp_server", mcp_tools, results)

    ok = all(r["ok"] for r in results if r["required"])
    return {"ok": ok, "workdir": str(workdir), "checks": results}


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="oaa-selftest")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--require-embedded", action="store_true")
    args = parser.parse_args(argv)
    report = run(args.output_dir, args.require_embedded)
    report_path = Path(report["workdir"]) / "selftest_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    # Blender writes its own log lines to stdout, so the report goes on one
    # marked line that tools can find with `grep ^OAA_SELFTEST_JSON:`.
    sys.stdout.flush()
    print(REPORT_MARKER + json.dumps(report), flush=True)
    for check in report["checks"]:
        status = "PASS" if check["ok"] else ("FAIL" if check["required"] else "SKIP")
        print(f"[{status}] {check['check']}", file=sys.stderr)
    print(f"report: {report_path}", file=sys.stderr)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
