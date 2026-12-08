"""Multi-objective harness: correctness + recover budget + snapshot isolation + inject survival."""
from __future__ import annotations

import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.store import Store
from engine.wal import Wal


RECOVER_BUDGET_MS = 500.0


def _fresh_store(tmp: Path) -> Store:
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    return Store(tmp, mem_flush_bytes=2048)


def case_put_get_roundtrip() -> Dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix="walspill-rt-"))
    try:
        s = _fresh_store(tmp)
        s.put("k1", "v1")
        s.put("k2", "v2")
        s.flush()
        ok = s.get("k1") == "v1" and s.get("k2") == "v2"
        return {"name": "put_get_roundtrip", "ok": ok, "detail": "roundtrip"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_recover_after_flush() -> Dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix="walspill-rec-"))
    try:
        s = _fresh_store(tmp)
        for i in range(50):
            s.put(f"r-{i}", f"val-{i}")
        s.flush()
        s.put("after", "flush")
        report = s.reload()
        ok = (
            report["ok"]
            and s.get("r-0") == "val-0"
            and s.get("after") == "flush"
            and report["elapsed_ms"] <= RECOVER_BUDGET_MS
        )
        return {
            "name": "recover_after_flush",
            "ok": ok,
            "detail": report,
            "budget_ms": RECOVER_BUDGET_MS,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_halfwrite_survives() -> Dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix="walspill-hw-"))
    try:
        s = _fresh_store(tmp)
        for i in range(30):
            s.put(f"h-{i}", f"v-{i}")
        s.flush()
        s.put("tail", "live")
        # inject half-write on WAL tail
        Wal(tmp / "wal.log").corrupt_last_page(48)
        crashed = False
        try:
            report = s.reload()
            # must not raise; prior flushed keys remain
            ok_data = s.get("h-0") == "v-0"
            ok = report["ok"] and ok_data and not crashed
        except Exception as e:  # noqa: BLE001
            crashed = True
            ok = False
            report = {"error": str(e)}
        return {
            "name": "halfwrite_survives",
            "ok": ok,
            "crashed": crashed,
            "detail": report,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_truncate_survives() -> Dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix="walspill-tr-"))
    try:
        s = _fresh_store(tmp)
        for i in range(20):
            s.put(f"t-{i}", f"v-{i}")
        s.flush()
        s.put("x", "1")
        s.put("y", "2")
        size = (tmp / "wal.log").stat().st_size
        Wal(tmp / "wal.log").truncate_to(max(0, size - 17))
        crashed = False
        try:
            report = s.reload()
            ok = report["ok"] and s.get("t-0") == "v-0"
        except Exception as e:  # noqa: BLE001
            crashed = True
            ok = False
            report = {"error": str(e)}
        return {"name": "truncate_survives", "ok": ok, "crashed": crashed, "detail": report}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_snapshot_during_compact() -> Dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix="walspill-snap-"))
    try:
        s = _fresh_store(tmp)
        s.put("stable", "old")
        s.flush()
        sid = s.open_snapshot()
        s.put("stable", "new")
        s.flush()
        # force multiple tables then compact while reading snapshot
        for i in range(10):
            s.put(f"n-{i}", str(i))
        s.flush()
        errs: List[str] = []

        def reader():
            for _ in range(40):
                v = s.get("stable", snapshot_id=sid)
                if v != "old":
                    errs.append(f"dirty:{v}")
                time.sleep(0.005)

        th = threading.Thread(target=reader)
        th.start()
        s.compact()
        th.join()
        live = s.get("stable")
        ok = len(errs) == 0 and live == "new"
        return {
            "name": "snapshot_during_compact",
            "ok": ok,
            "errors": errs[:5],
            "live": live,
            "snap": s.get("stable", snapshot_id=sid),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_ooo_wal_append_detect() -> Dict[str, Any]:
    """Append a forged out-of-order seq frame and ensure reload does not crash."""
    tmp = Path(tempfile.mkdtemp(prefix="walspill-ooo-"))
    try:
        s = _fresh_store(tmp)
        s.put("a", "1")
        s.flush()
        # manually append corrupt/ooo by truncating mid-record then writing garbage magic
        wal_path = tmp / "wal.log"
        with wal_path.open("ab") as f:
            f.write(b"BAD!\x00\x00\x00\x01\x00\x00\x00\x01\xff\xff\xff\xff\xff\xff\xff\xff")
        crashed = False
        try:
            report = s.reload()
            ok = report["ok"] and s.get("a") == "1"
        except Exception as e:  # noqa: BLE001
            crashed = True
            ok = False
            report = {"error": str(e)}
        return {"name": "ooo_wal_detect", "ok": ok, "crashed": crashed, "detail": report}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


CASES = [
    case_put_get_roundtrip,
    case_recover_after_flush,
    case_halfwrite_survives,
    case_truncate_survives,
    case_snapshot_during_compact,
    case_ooo_wal_append_detect,
]


def run_suite() -> Dict[str, Any]:
    results = []
    for fn in CASES:
        results.append(fn())
    passed = sum(1 for r in results if r.get("ok"))
    return {
        "ok": passed == len(results),
        "passed": passed,
        "total": len(results),
        "recover_budget_ms": RECOVER_BUDGET_MS,
        "cases": results,
    }


if __name__ == "__main__":
    import json

    print(json.dumps(run_suite(), ensure_ascii=False, indent=2))
