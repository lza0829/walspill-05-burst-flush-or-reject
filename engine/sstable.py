"""Simple SSTable: sorted key/value file + sidecar index of offsets."""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from .memtable import Entry, Memtable

REC = struct.Struct("<IIQ")  # key_len, val_len, seq; val_len==0xFFFFFFFF means tombstone


@dataclass
class SSTableMeta:
    table_id: int
    path: str
    index_path: str
    min_seq: int
    max_seq: int
    count: int


class SSTable:
    def __init__(self, path: Path, index_path: Path, meta: SSTableMeta):
        self.path = path
        self.index_path = index_path
        self.meta = meta
        self._index: Dict[bytes, int] = {}
        if index_path.exists():
            raw = json.loads(index_path.read_text(encoding="utf-8"))
            self._index = {bytes.fromhex(k): v for k, v in raw.items()}

    @classmethod
    def flush_from_memtable(cls, directory: Path, table_id: int, mem: Memtable) -> "SSTable":
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"sst-{table_id:06d}.dat"
        index_path = directory / f"sst-{table_id:06d}.idx"
        index: Dict[str, int] = {}
        min_seq = 2**63
        max_seq = 0
        count = 0
        with path.open("wb") as f:
            for key, entry in mem.items_sorted():
                off = f.tell()
                val = entry.value if entry.value is not None else b""
                val_len = 0xFFFFFFFF if entry.value is None else len(val)
                f.write(REC.pack(len(key), val_len & 0xFFFFFFFF, entry.seq))
                f.write(key)
                if entry.value is not None:
                    f.write(val)
                index[key.hex()] = off
                min_seq = min(min_seq, entry.seq)
                max_seq = max(max_seq, entry.seq)
                count += 1
        if count == 0:
            min_seq = 0
        index_path.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
        meta = SSTableMeta(
            table_id=table_id,
            path=str(path),
            index_path=str(index_path),
            min_seq=min_seq,
            max_seq=max_seq,
            count=count,
        )
        meta_path = directory / f"sst-{table_id:06d}.meta.json"
        meta_path.write_text(json.dumps(meta.__dict__, ensure_ascii=False, indent=2), encoding="utf-8")
        return cls(path, index_path, meta)

    def get(self, key: bytes) -> Optional[Entry]:
        off = self._index.get(key)
        if off is None:
            return None
        with self.path.open("rb") as f:
            f.seek(off)
            header = f.read(REC.size)
            if len(header) < REC.size:
                return None
            key_len, val_len, seq = REC.unpack(header)
            k = f.read(key_len)
            if k != key:
                return None
            if val_len == 0xFFFFFFFF:
                return Entry(value=None, seq=seq)
            val = f.read(val_len)
            return Entry(value=val, seq=seq)

    def iter_entries(self) -> Iterator[Tuple[bytes, Entry]]:
        with self.path.open("rb") as f:
            while True:
                header = f.read(REC.size)
                if len(header) < REC.size:
                    break
                key_len, val_len, seq = REC.unpack(header)
                key = f.read(key_len)
                if val_len == 0xFFFFFFFF:
                    yield key, Entry(value=None, seq=seq)
                else:
                    val = f.read(val_len)
                    yield key, Entry(value=val, seq=seq)

    @staticmethod
    def load_all(directory: Path) -> List["SSTable"]:
        tables: List[SSTable] = []
        if not directory.exists():
            return tables
        for meta_path in sorted(directory.glob("sst-*.meta.json")):
            raw = json.loads(meta_path.read_text(encoding="utf-8"))
            meta = SSTableMeta(**raw)
            tables.append(SSTable(Path(meta.path), Path(meta.index_path), meta))
        return tables
