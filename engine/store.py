"""LSM Store: WAL + memtable + SSTables + compaction + snapshots."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from .compaction import compact_tables
from .memtable import Memtable
from .recover import recover_store, report_to_dict
from .sstable import SSTable
from .wal import Wal


@dataclass
class Snapshot:
    snap_id: int
    max_seq: int
    created_at: float


class Store:
    def __init__(self, root: Path, *, mem_flush_bytes: int = 64 * 1024):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "sst").mkdir(exist_ok=True)
        self.mem_flush_bytes = mem_flush_bytes
        self._lock = threading.RLock()
        self.mem, self.tables, self.wal, self.last_recover = recover_store(self.root)
        self._next_table_id = self._max_table_id() + 1
        self._snapshots: Dict[int, Snapshot] = {}
        self._next_snap = 1
        self._compacting = False
        self._ops = 0
        self._seed_marker = self.root / "seeded.json"

    def _max_table_id(self) -> int:
        if not self.tables:
            return 0
        return max(t.meta.table_id for t in self.tables)

    def put(self, key: str, value: str) -> int:
        with self._lock:
            seq = self.wal.append(key.encode("utf-8"), value.encode("utf-8"))
            self.mem.put(key.encode("utf-8"), value.encode("utf-8"), seq)
            self._ops += 1
            if self.mem.approx_bytes() >= self.mem_flush_bytes:
                self._flush_unlocked()
            return seq

    def delete(self, key: str) -> int:
        with self._lock:
            seq = self.wal.append(key.encode("utf-8"), b"", tombstone=True)
            self.mem.delete(key.encode("utf-8"), seq)
            self._ops += 1
            return seq

    def get(self, key: str, *, snapshot_id: Optional[int] = None) -> Optional[str]:
        kb = key.encode("utf-8")
        max_seq = None
        if snapshot_id is not None:
            snap = self._snapshots.get(snapshot_id)
            if snap is None:
                raise KeyError(f"snapshot {snapshot_id} not found")
            max_seq = snap.max_seq
        with self._lock:
            best_seq = -1
            best_val: Optional[bytes] = None
            found = False

            def consider(entry) -> None:
                nonlocal best_seq, best_val, found
                if entry is None:
                    return
                if max_seq is not None and entry.seq > max_seq:
                    return
                if entry.seq >= best_seq:
                    best_seq = entry.seq
                    best_val = entry.value
                    found = True

            consider(self.mem.get(kb))
            # newer tables first
            for t in sorted(self.tables, key=lambda x: x.meta.table_id, reverse=True):
                consider(t.get(kb))
            if not found:
                return None
            if best_val is None:
                return None
            return best_val.decode("utf-8")

    def _flush_unlocked(self) -> Optional[int]:
        if len(self.mem) == 0:
            return None
        table = SSTable.flush_from_memtable(self.root / "sst", self._next_table_id, self.mem)
        self._next_table_id += 1
        self.tables.append(table)
        self.mem.clear()
        # truncate WAL after successful flush — keep file but cut committed prefix softly by rewrite empty
        # keep wal for recovery demos; mark checkpoint
        ckpt = {"flushed_through_table": table.meta.table_id, "max_seq": table.meta.max_seq}
        (self.root / "checkpoint.json").write_text(json.dumps(ckpt), encoding="utf-8")
        return table.meta.table_id

    def flush(self) -> Optional[int]:
        with self._lock:
            return self._flush_unlocked()

    def compact(self) -> Dict[str, Any]:
        with self._lock:
            if len(self.tables) < 2:
                return {"ok": True, "merged": 0, "new_table": None}
            self._compacting = True
            try:
                sources = list(self.tables)
                new_table, obsolete = compact_tables(self.root / "sst", sources, self._next_table_id)
                self._next_table_id += 1
                # 有未释放快照时保留旧表，避免合并丢掉快照仍可见的旧版本
                if self._snapshots:
                    kept_ids = {t.meta.table_id for t in obsolete}
                    self.tables = [new_table] + [t for t in self.tables if t.meta.table_id in kept_ids]
                else:
                    for t in obsolete:
                        Path(t.meta.path).unlink(missing_ok=True)
                        Path(t.meta.index_path).unlink(missing_ok=True)
                        Path(t.path.parent / f"sst-{t.meta.table_id:06d}.meta.json").unlink(missing_ok=True)
                    self.tables = [new_table]
                return {
                    "ok": True,
                    "merged": len(obsolete),
                    "new_table": new_table.meta.table_id,
                    "count": new_table.meta.count,
                    "retained_for_snapshots": bool(self._snapshots),
                }
            finally:
                self._compacting = False

    def open_snapshot(self) -> int:
        with self._lock:
            max_seq = self.wal._seq
            sid = self._next_snap
            self._next_snap += 1
            self._snapshots[sid] = Snapshot(snap_id=sid, max_seq=max_seq, created_at=time.time())
            return sid

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "root": str(self.root),
                "wal_bytes": self.wal.size,
                "wal_seq": self.wal._seq,
                "mem_keys": len(self.mem),
                "mem_bytes": self.mem.approx_bytes(),
                "sst_count": len(self.tables),
                "sst": [
                    {
                        "id": t.meta.table_id,
                        "count": t.meta.count,
                        "min_seq": t.meta.min_seq,
                        "max_seq": t.meta.max_seq,
                    }
                    for t in self.tables
                ],
                "snapshots": [
                    {"id": s.snap_id, "max_seq": s.max_seq, "created_at": s.created_at}
                    for s in self._snapshots.values()
                ],
                "compacting": self._compacting,
                "ops": self._ops,
                "last_recover": report_to_dict(self.last_recover) if self.last_recover else None,
            }

    def reload(self) -> Dict[str, Any]:
        """Simulate cold start without killing the API process."""
        with self._lock:
            self.mem, self.tables, self.wal, self.last_recover = recover_store(self.root)
            self._next_table_id = self._max_table_id() + 1
            return report_to_dict(self.last_recover)

    def seed_if_needed(self) -> None:
        if self._seed_marker.exists():
            return
        samples = {
            "alpha": "one",
            "bravo": "two",
            "charlie": "three",
            "delta": "four",
            "echo": "five",
        }
        for k, v in samples.items():
            self.put(k, v)
        self.flush()
        for i in range(20):
            self.put(f"bulk-{i:03d}", f"v{i}")
        self.flush()
        self._seed_marker.write_text(json.dumps({"seeded": True, "keys": len(samples) + 20}), encoding="utf-8")
