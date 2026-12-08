"""Append-only write-ahead log with fixed-size framing."""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

MAGIC = b"WAL1"
HEADER = struct.Struct("<4sIIQ")  # magic, key_len, val_len, seq
CRC = struct.Struct("<I")


def _crc32(data: bytes) -> int:
    import zlib

    return zlib.crc32(data) & 0xFFFFFFFF


@dataclass
class WalRecord:
    seq: int
    key: bytes
    value: bytes  # empty means delete tombstone when flagged
    tombstone: bool = False


class Wal:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.touch()
        self._seq = self._scan_max_seq()

    def _scan_max_seq(self) -> int:
        max_seq = 0
        for rec in self.iter_records(strict=False):
            max_seq = max(max_seq, rec.seq)
        return max_seq

    @property
    def next_seq(self) -> int:
        return self._seq + 1

    @property
    def size(self) -> int:
        return self.path.stat().st_size if self.path.exists() else 0

    def append(self, key: bytes, value: bytes, *, tombstone: bool = False) -> int:
        self._seq += 1
        seq = self._seq
        # tombstone encoded as value b"\x00TOMB" sentinel kept in payload meta bit via high bit of key_len
        key_len = len(key)
        if tombstone:
            key_len |= 0x80000000
        body = key + value
        header = HEADER.pack(MAGIC, key_len & 0xFFFFFFFF, len(value), seq)
        digest = _crc32(header + body)
        with self.path.open("ab") as f:
            f.write(header)
            f.write(body)
            f.write(CRC.pack(digest))
            f.flush()
            os.fsync(f.fileno())
        return seq

    def iter_records(self, *, strict: bool = True) -> Iterator[WalRecord]:
        if not self.path.exists():
            return
        data = self.path.read_bytes()
        off = 0
        n = len(data)
        while off + HEADER.size + CRC.size <= n:
            try:
                magic, key_len_raw, val_len, seq = HEADER.unpack_from(data, off)
            except struct.error:
                if strict:
                    raise
                break
            if magic != MAGIC:
                if strict:
                    raise ValueError(f"bad wal magic at {off}")
                break
            tombstone = bool(key_len_raw & 0x80000000)
            key_len = key_len_raw & 0x7FFFFFFF
            total = HEADER.size + key_len + val_len + CRC.size
            if off + total > n:
                if strict:
                    raise ValueError(f"truncated wal record at {off}")
                break
            body = data[off + HEADER.size : off + HEADER.size + key_len + val_len]
            (digest,) = CRC.unpack_from(data, off + HEADER.size + key_len + val_len)
            header = data[off : off + HEADER.size]
            if _crc32(header + body) != digest:
                if strict:
                    raise ValueError(f"wal crc mismatch at {off}")
                break
            key = body[:key_len]
            value = body[key_len:]
            yield WalRecord(seq=seq, key=key, value=value, tombstone=tombstone)
            off += total

    def truncate_to(self, nbytes: int) -> None:
        with self.path.open("r+b") as f:
            f.truncate(nbytes)

    def corrupt_last_page(self, page: int = 64) -> None:
        """Overwrite the last `page` bytes with zeros (half-write simulation)."""
        size = self.size
        if size == 0:
            return
        start = max(0, size - page)
        with self.path.open("r+b") as f:
            f.seek(start)
            f.write(b"\x00" * (size - start))
            f.flush()
            os.fsync(f.fileno())
