"""In-memory sorted map with sequence stamps."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterator, Optional, Tuple


@dataclass
class Entry:
    value: Optional[bytes]  # None = tombstone
    seq: int


class Memtable:
    def __init__(self):
        self._data: Dict[bytes, Entry] = {}

    def put(self, key: bytes, value: bytes, seq: int) -> None:
        self._data[key] = Entry(value=value, seq=seq)

    def delete(self, key: bytes, seq: int) -> None:
        self._data[key] = Entry(value=None, seq=seq)

    def get(self, key: bytes) -> Optional[Entry]:
        return self._data.get(key)

    def __len__(self) -> int:
        return len(self._data)

    def items_sorted(self) -> Iterator[Tuple[bytes, Entry]]:
        for k in sorted(self._data.keys()):
            yield k, self._data[k]

    def clear(self) -> None:
        self._data.clear()

    def approx_bytes(self) -> int:
        total = 0
        for k, e in self._data.items():
            total += len(k) + (len(e.value) if e.value else 0) + 16
        return total
