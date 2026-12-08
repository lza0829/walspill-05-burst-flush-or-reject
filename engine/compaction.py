"""Merge SSTables into a new generation, dropping older seq / tombstones when safe."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

from .memtable import Entry, Memtable
from .sstable import SSTable


def compact_tables(directory: Path, tables: List[SSTable], next_id: int) -> Tuple[SSTable, List[SSTable]]:
    """Merge all given tables into one. Returns (new_table, obsolete_tables)."""
    merged: Dict[bytes, Entry] = {}
    # later tables / higher seq win — process in table_id order then seq
    ordered = sorted(tables, key=lambda t: t.meta.table_id)
    for t in ordered:
        for key, entry in t.iter_entries():
            cur = merged.get(key)
            if cur is None or entry.seq >= cur.seq:
                merged[key] = entry
    mem = Memtable()
    for key, entry in merged.items():
        if entry.value is None:
            # drop tombstone if compacting full set (no older tables kept)
            continue
        mem.put(key, entry.value, entry.seq)
    new_table = SSTable.flush_from_memtable(directory, next_id, mem)
    return new_table, ordered
