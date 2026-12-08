from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.store import Store
from harness.suite import run_suite

DATA = Path(os.environ.get("WALSPILL_DATA", str(ROOT / "data" / "store")))
store = Store(DATA)
store.seed_if_needed()

app = FastAPI(title="志溢 walspill", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class KvIn(BaseModel):
    key: str = Field(min_length=1, max_length=256)
    value: str = Field(max_length=4096)


class KeyIn(BaseModel):
    key: str


@app.get("/api/健康")
def health() -> Dict[str, Any]:
    return {"ok": True, "service": "walspill", "data": str(DATA)}


@app.get("/api/状态")
def status() -> Dict[str, Any]:
    return store.status()


@app.post("/api/写入")
def write_kv(body: KvIn) -> Dict[str, Any]:
    seq = store.put(body.key, body.value)
    return {"ok": True, "seq": seq}


@app.post("/api/删除")
def delete_kv(body: KeyIn) -> Dict[str, Any]:
    seq = store.delete(body.key)
    return {"ok": True, "seq": seq}


@app.get("/api/读取")
def read_kv(key: str, snapshot_id: Optional[int] = None) -> Dict[str, Any]:
    try:
        val = store.get(key, snapshot_id=snapshot_id)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    return {"key": key, "value": val, "snapshot_id": snapshot_id}


@app.post("/api/刷盘")
def flush() -> Dict[str, Any]:
    tid = store.flush()
    return {"ok": True, "table_id": tid}


@app.post("/api/合并")
def compact() -> Dict[str, Any]:
    return store.compact()


@app.post("/api/快照")
def snapshot() -> Dict[str, Any]:
    sid = store.open_snapshot()
    return {"ok": True, "snapshot_id": sid}


@app.post("/api/冷启恢复")
def reload() -> Dict[str, Any]:
    return store.reload()


@app.post("/api/注入/半写")
def inject_halfwrite(page: int = 64) -> Dict[str, Any]:
    store.wal.corrupt_last_page(page)
    return {"ok": True, "wal_bytes": store.wal.size, "page": page}


@app.post("/api/注入/截断")
def inject_truncate(cut: int = 17) -> Dict[str, Any]:
    size = store.wal.size
    store.wal.truncate_to(max(0, size - cut))
    return {"ok": True, "before": size, "after": store.wal.size}


@app.post("/api/harness/suite")
def harness_suite() -> Dict[str, Any]:
    return run_suite()
