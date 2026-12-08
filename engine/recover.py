"""Cold-start recovery from WAL + existing SSTables."""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

from .memtable import Memtable
from .sstable import SSTable
from .wal import Wal


@dataclass
class RecoverReport:
    ok: bool
    elapsed_ms: float
    replayed: int
    skipped_corrupt: int
    wal_bytes: int
    sst_count: int
    detail: str


def recover_store(root: Path, *, tolerate_tail: bool = True) -> tuple[Memtable, list[SSTable], Wal, RecoverReport]:
    t0 = time.perf_counter()
    wal = Wal(root / "wal.log")
    tables = SSTable.load_all(root / "sst")
    max_persisted = 0
    for t in tables:
        max_persisted = max(max_persisted, t.meta.max_seq)

    mem = Memtable()
    replayed = 0
    skipped = 0
    try:
        for rec in wal.iter_records(strict=not tolerate_tail):
            if rec.seq <= max_persisted:
                continue
            if rec.tombstone:
                mem.delete(rec.key, rec.seq)
            else:
                mem.put(rec.key, rec.value, rec.seq)
            replayed += 1
        ok = True
        detail = "recovered"
    except ValueError as e:
        if not tolerate_tail:
            elapsed = (time.perf_counter() - t0) * 1000
            return mem, tables, wal, RecoverReport(
                ok=False,
                elapsed_ms=elapsed,
                replayed=replayed,
                skipped_corrupt=skipped,
                wal_bytes=wal.size,
                sst_count=len(tables),
                detail=str(e),
            )
        # soft path: re-scan non-strict
        mem = Memtable()
        replayed = 0
        for rec in wal.iter_records(strict=False):
            if rec.seq <= max_persisted:
                continue
            if rec.tombstone:
                mem.delete(rec.key, rec.seq)
            else:
                mem.put(rec.key, rec.value, rec.seq)
            replayed += 1
        skipped = 1
        ok = True
        detail = f"tolerated_tail:{e}"

    elapsed = (time.perf_counter() - t0) * 1000
    report = RecoverReport(
        ok=ok,
        elapsed_ms=elapsed,
        replayed=replayed,
        skipped_corrupt=skipped,
        wal_bytes=wal.size,
        sst_count=len(tables),
        detail=detail,
    )
    return mem, tables, wal, report


def report_to_dict(r: RecoverReport) -> Dict[str, Any]:
    return {
        "ok": r.ok,
        "elapsed_ms": round(r.elapsed_ms, 3),
        "replayed": r.replayed,
        "skipped_corrupt": r.skipped_corrupt,
        "wal_bytes": r.wal_bytes,
        "sst_count": r.sst_count,
        "detail": r.detail,
    }
