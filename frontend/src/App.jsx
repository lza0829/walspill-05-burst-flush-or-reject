import React, { useCallback, useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  const text = await res.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    data = { raw: text };
  }
  if (!res.ok) throw new Error(data.detail || data.error || res.statusText);
  return data;
}

function Shell({ children }) {
  const links = [
    ["/", "引擎概览"],
    ["/wal", "预写日志"],
    ["/mem", "内存表"],
    ["/sst", "落磁盘表"],
    ["/compact", "合并整理"],
    ["/snap", "快照读"],
    ["/inject", "故障注入"],
    ["/recover", "冷启恢复"],
    ["/bench", "压测对读"],
  ];
  return (
    <div className="shell">
      <aside className="side">
        <h2 className="brand">志溢</h2>
        <div className="tag">WAL · LSM 观测</div>
        <nav className="nav">
          {links.map(([to, label]) => (
            <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => (isActive ? "active" : "")}>
              {label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <main className="main">{children}</main>
    </div>
  );
}

function useStatus(pollMs = 0) {
  const [st, setSt] = useState(null);
  const [err, setErr] = useState("");
  const refresh = useCallback(async () => {
    try {
      setSt(await api("/api/状态"));
      setErr("");
    } catch (e) {
      setErr(String(e.message || e));
    }
  }, []);
  useEffect(() => {
    refresh();
    if (!pollMs) return undefined;
    const id = setInterval(refresh, pollMs);
    return () => clearInterval(id);
  }, [refresh, pollMs]);
  return { st, err, refresh };
}

function Kv({ label, value }) {
  return (
    <div className="card">
      <div className="k">{label}</div>
      <div className="v">{value ?? "—"}</div>
    </div>
  );
}

function Overview() {
  const { st, err, refresh } = useStatus(3000);
  const last = st?.last_recover;
  return (
    <>
      <h1>引擎概览</h1>
      <p className="lead">查看预写日志水位、内存表与落磁盘表数量。数据目录由服务端持有。</p>
      <div className="row">
        <button type="button" onClick={refresh}>刷新</button>
      </div>
      {err && <p className="bad">{err}</p>}
      {st && (
        <>
          <div className="cards">
            <Kv label="WAL 字节" value={st.wal_bytes} />
            <Kv label="WAL 序号" value={st.wal_seq} />
            <Kv label="内存表键数" value={st.mem_keys} />
            <Kv label="落磁盘表" value={st.sst_count} />
            <Kv label="写入次数" value={st.ops} />
            <Kv label="合并中" value={st.compacting ? "是" : "否"} />
          </div>
          {last && (
            <>
              <h2 style={{ fontFamily: "var(--serif)", fontSize: "1.15rem", marginTop: "1.2rem" }}>最近一次恢复</h2>
              <div className="cards">
                <Kv label="结果" value={last.ok ? "成功" : "失败"} />
                <Kv label="耗时 ms" value={last.elapsed_ms} />
                <Kv label="重放条数" value={last.replayed} />
                <Kv label="跳过损坏" value={last.skipped_corrupt} />
              </div>
              {last.detail && <p className="lead">说明：{last.detail}</p>}
            </>
          )}
          {(st.snapshots || []).length > 0 && (
            <>
              <h2 style={{ fontFamily: "var(--serif)", fontSize: "1.15rem", marginTop: "1.2rem" }}>已打开快照</h2>
              <table className="table">
                <thead>
                  <tr><th>快照号</th><th>序号上限</th></tr>
                </thead>
                <tbody>
                  {st.snapshots.map((s) => (
                    <tr key={s.id}><td>{s.id}</td><td>{s.max_seq}</td></tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </>
      )}
    </>
  );
}

function WalPage() {
  const { st, refresh } = useStatus();
  const [key, setKey] = useState("demo");
  const [val, setVal] = useState("1");
  const [msg, setMsg] = useState("");
  return (
    <>
      <h1>预写日志</h1>
      <p className="lead">写入先追加到预写日志，再进入内存表。</p>
      <div className="row">
        <input value={key} onChange={(e) => setKey(e.target.value)} placeholder="键" />
        <input value={val} onChange={(e) => setVal(e.target.value)} placeholder="值" />
        <button
          type="button"
          onClick={async () => {
            const r = await api("/api/写入", { method: "POST", body: JSON.stringify({ key, value: val }) });
            setMsg(`已追加，序号 ${r.seq}`);
            refresh();
          }}
        >
          追加写入
        </button>
        <button type="button" className="ghost" onClick={refresh}>刷新水位</button>
      </div>
      {msg && <p className="ok">{msg}</p>}
      {st && (
        <div className="cards">
          <Kv label="字节" value={st.wal_bytes} />
          <Kv label="序号" value={st.wal_seq} />
        </div>
      )}
    </>
  );
}

function MemPage() {
  const { st, refresh } = useStatus();
  const [msg, setMsg] = useState("");
  return (
    <>
      <h1>内存表</h1>
      <p className="lead">尚未刷盘的键值驻留在内存表；体积到阈值会触发刷盘。</p>
      <div className="row">
        <button type="button" onClick={refresh}>刷新</button>
        <button
          type="button"
          className="ghost"
          onClick={async () => {
            const r = await api("/api/刷盘", { method: "POST", body: "{}" });
            setMsg(r.table_id == null ? "内存表为空，未生成新表" : `已刷盘，表号 ${r.table_id}`);
            refresh();
          }}
        >
          立即刷盘
        </button>
      </div>
      {msg && <p className="ok">{msg}</p>}
      {st && (
        <div className="cards">
          <Kv label="键数" value={st.mem_keys} />
          <Kv label="估算字节" value={st.mem_bytes} />
        </div>
      )}
    </>
  );
}

function SstPage() {
  const { st, refresh } = useStatus();
  return (
    <>
      <h1>落磁盘表</h1>
      <p className="lead">刷盘后生成不可变落磁盘表，按序号范围可查。</p>
      <div className="row"><button type="button" onClick={refresh}>刷新</button></div>
      {st && (
        <table className="table">
          <thead>
            <tr><th>表号</th><th>键数</th><th>最小序号</th><th>最大序号</th></tr>
          </thead>
          <tbody>
            {(st.sst || []).length === 0 ? (
              <tr><td colSpan={4}>暂无落磁盘表</td></tr>
            ) : (
              (st.sst || []).map((t) => (
                <tr key={t.id}>
                  <td>{t.id}</td>
                  <td>{t.count}</td>
                  <td>{t.min_seq}</td>
                  <td>{t.max_seq}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      )}
    </>
  );
}

function CompactPage() {
  const { st, refresh } = useStatus();
  const [out, setOut] = useState(null);
  return (
    <>
      <h1>合并整理</h1>
      <p className="lead">将多份落磁盘表合并，清理过期版本与删除标记。</p>
      <div className="row">
        <button
          type="button"
          onClick={async () => {
            setOut(await api("/api/合并", { method: "POST", body: "{}" }));
            refresh();
          }}
        >
          执行合并
        </button>
        <button type="button" className="ghost" onClick={refresh}>刷新</button>
      </div>
      {st && <p>当前表数：{st.sst_count}{st.compacting ? "（合并中）" : ""}</p>}
      {out && (
        <div className="cards">
          <Kv label="结果" value={out.ok ? "完成" : "未完成"} />
          <Kv label="合并表数" value={out.merged ?? 0} />
          <Kv label="新表号" value={out.new_table ?? "无"} />
          <Kv label="新表键数" value={out.count ?? "—"} />
          <Kv label="为快照保留旧表" value={out.retained_for_snapshots ? "是" : "否"} />
        </div>
      )}
    </>
  );
}

function SnapPage() {
  const [sid, setSid] = useState("");
  const [key, setKey] = useState("alpha");
  const [out, setOut] = useState(null);
  const { refresh } = useStatus();
  return (
    <>
      <h1>快照读</h1>
      <p className="lead">打开快照后，按快照序号上限读取，合并整理期间也不应读到更新值。</p>
      <div className="row">
        <button
          type="button"
          onClick={async () => {
            const r = await api("/api/快照", { method: "POST", body: "{}" });
            setSid(String(r.snapshot_id));
            refresh();
          }}
        >
          打开快照
        </button>
        <input value={key} onChange={(e) => setKey(e.target.value)} placeholder="键" />
        <input value={sid} onChange={(e) => setSid(e.target.value)} placeholder="快照号" />
        <button
          type="button"
          className="ghost"
          onClick={async () => {
            const q = new URLSearchParams({ key });
            if (sid) q.set("snapshot_id", sid);
            setOut(await api(`/api/读取?${q}`));
          }}
        >
          读取
        </button>
      </div>
      {out && (
        <div className="cards">
          <Kv label="键" value={out.key} />
          <Kv label="值" value={out.value == null ? "（空）" : out.value} />
          <Kv label="快照号" value={out.snapshot_id ?? "直播"} />
        </div>
      )}
    </>
  );
}

function InjectPage() {
  const [out, setOut] = useState(null);
  const [kind, setKind] = useState("");
  return (
    <>
      <h1>故障注入</h1>
      <p className="lead">对预写日志尾部做半写覆盖或截断，随后用冷启恢复验证是否仍可启动。</p>
      <div className="row">
        <button
          type="button"
          onClick={async () => {
            setKind("半写");
            setOut(await api("/api/注入/半写", { method: "POST", body: "{}" }));
          }}
        >
          注入半写
        </button>
        <button
          type="button"
          className="ghost"
          onClick={async () => {
            setKind("截断");
            setOut(await api("/api/注入/截断", { method: "POST", body: "{}" }));
          }}
        >
          注入截断
        </button>
      </div>
      {out && (
        <div className="cards">
          <Kv label="注入类型" value={kind} />
          <Kv label="结果" value={out.ok ? "已注入" : "失败"} />
          {"wal_bytes" in out && <Kv label="当前 WAL 字节" value={out.wal_bytes} />}
          {"page" in out && <Kv label="半写覆盖字节" value={out.page} />}
          {"before" in out && <Kv label="截断前字节" value={out.before} />}
          {"after" in out && <Kv label="截断后字节" value={out.after} />}
        </div>
      )}
    </>
  );
}

function RecoverPage() {
  const [out, setOut] = useState(null);
  const { refresh } = useStatus();
  return (
    <>
      <h1>冷启恢复</h1>
      <p className="lead">不杀进程，重新从落磁盘表与预写日志装载，并回报耗时。</p>
      <div className="row">
        <button
          type="button"
          onClick={async () => {
            setOut(await api("/api/冷启恢复", { method: "POST", body: "{}" }));
            refresh();
          }}
        >
          执行恢复
        </button>
      </div>
      {out && (
        <>
          <p className={out.ok ? "ok" : "bad"}>{out.ok ? "恢复成功" : "恢复失败"}</p>
          <div className="cards">
            <Kv label="耗时 ms" value={out.elapsed_ms} />
            <Kv label="重放条数" value={out.replayed} />
            <Kv label="跳过损坏" value={out.skipped_corrupt} />
            <Kv label="WAL 字节" value={out.wal_bytes} />
            <Kv label="落磁盘表数" value={out.sst_count} />
          </div>
          {out.detail && <p className="lead">说明：{out.detail}</p>}
        </>
      )}
    </>
  );
}

function BenchPage() {
  const [out, setOut] = useState(null);
  const [busy, setBusy] = useState(false);
  return (
    <>
      <h1>压测对读</h1>
      <p className="lead">跑多目标套件：往返正确、恢复耗时预算、半写/截断存活、合并中快照隔离。</p>
      <div className="row">
        <button
          type="button"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              setOut(await api("/api/harness/suite", { method: "POST", body: "{}" }));
            } finally {
              setBusy(false);
            }
          }}
        >
          {busy ? "运行中…" : "运行套件"}
        </button>
      </div>
      {out && (
        <>
          <p className={out.ok ? "ok" : "bad"}>
            {out.ok ? "全部通过" : "未全部通过"} · {out.passed}/{out.total} · 恢复预算 {out.recover_budget_ms} ms
          </p>
          <table className="table">
            <thead>
              <tr><th>用例</th><th>结果</th><th>说明</th></tr>
            </thead>
            <tbody>
              {(out.cases || []).map((c) => (
                <tr key={c.name}>
                  <td>{c.name}</td>
                  <td className={c.ok ? "ok" : "bad"}>{c.ok ? "通过" : "失败"}</td>
                  <td>
                    {c.crashed ? "进程异常 " : ""}
                    {c.live != null ? `直播=${c.live} ` : ""}
                    {c.snap != null ? `快照=${c.snap} ` : ""}
                    {Array.isArray(c.errors) && c.errors.length ? c.errors.join("；") : ""}
                    {c.detail && typeof c.detail === "object" && c.detail.detail ? c.detail.detail : ""}
                    {typeof c.detail === "string" ? c.detail : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </>
  );
}

export default function App() {
  return (
    <Shell>
      <Routes>
        <Route path="/" element={<Overview />} />
        <Route path="/wal" element={<WalPage />} />
        <Route path="/mem" element={<MemPage />} />
        <Route path="/sst" element={<SstPage />} />
        <Route path="/compact" element={<CompactPage />} />
        <Route path="/snap" element={<SnapPage />} />
        <Route path="/inject" element={<InjectPage />} />
        <Route path="/recover" element={<RecoverPage />} />
        <Route path="/bench" element={<BenchPage />} />
      </Routes>
    </Shell>
  );
}
