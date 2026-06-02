import { useEffect, useState, useCallback } from "react";
import "@/App.css";
import axios from "axios";
import {
  Activity, AlertTriangle, CheckCircle2, XCircle, Pause, Play, ZapOff,
  TrendingUp, TrendingDown, Clock, DollarSign, Shield, Cpu, Target,
} from "lucide-react";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
const API = `${BACKEND_URL}/api`;

const cls = (...xs) => xs.filter(Boolean).join(" ");
const fmt$ = (n) => (n == null ? "—" : (n >= 0 ? "+$" : "-$") + Math.abs(n).toFixed(2));
const fmtPct = (n) => (n == null ? "—" : n.toFixed(1) + "%");

// ─────────────────────────── Compliance Banner ──────────────────────────
const ComplianceBanner = ({ data }) => (
  <div className="border border-amber-500/40 bg-amber-950/30 px-4 py-2 text-amber-200 text-xs font-mono flex items-center gap-3" data-testid="compliance-banner">
    <Shield size={14} className="text-amber-400" />
    <span className="text-amber-300 font-bold">{data?.account || "—"}</span>
    <span className="text-amber-400/60">|</span>
    <span>{data?.product || "—"}</span>
    <span className="text-amber-400/60">|</span>
    <span>Target ${data?.profit_target} · DD ${data?.trailing_dd} (EOD) · Max ${data?.max_risk_per_trade}/trade</span>
    <span className="text-amber-400/60 ml-auto">Mode: <span className="text-amber-300 uppercase">{data?.mode}</span> · Expires {data?.eval_expires}</span>
  </div>
);

// ─────────────────────────── Top-bar P&L / DD gauges ──────────────────────────
const GaugeRow = ({ gov, last_price }) => {
  const target = 3000;
  const targetPct = Math.min(100, Math.max(0, (gov?.realized_pnl || 0) / target * 100));
  const headroom = gov?.dd_headroom ?? 0;
  const headroomPct = Math.min(100, Math.max(0, headroom / 2000 * 100));
  return (
    <div className="grid grid-cols-5 gap-3 px-4 py-3 border-b border-zinc-800 bg-zinc-950" data-testid="gauge-row">
      <Stat label="Realized" value={fmt$(gov?.realized_pnl)} icon={<DollarSign size={14} />} color={(gov?.realized_pnl || 0) >= 0 ? "emerald" : "red"} testId="stat-realized" />
      <Stat label="Daily P&L" value={fmt$(gov?.daily_pnl)} icon={<Activity size={14} />} color={(gov?.daily_pnl || 0) >= 0 ? "emerald" : "red"} testId="stat-daily" />
      <Stat label="Target Progress" value={fmtPct(targetPct)} icon={<Target size={14} />} color="amber" sub={`$${(gov?.realized_pnl || 0).toFixed(0)} / $3000`} testId="stat-target" bar={targetPct} barColor="bg-amber-500" />
      <Stat label="DD Headroom" value={fmt$(headroom)} icon={<Shield size={14} />} color={headroom > 800 ? "emerald" : headroom > 400 ? "amber" : "red"} sub={`Bust line $${(gov?.bust_line || 0).toFixed(0)}`} testId="stat-dd" bar={headroomPct} barColor={headroom > 800 ? "bg-emerald-500" : headroom > 400 ? "bg-amber-500" : "bg-red-500"} />
      <Stat label="Last MNQ" value={last_price?.toFixed(2) || "—"} icon={<TrendingUp size={14} />} color="zinc" sub={`Trades today: ${gov?.trades_today || 0} / 3`} testId="stat-price" />
    </div>
  );
};

const Stat = ({ label, value, icon, color = "zinc", sub, bar, barColor, testId }) => {
  const colorMap = {
    emerald: "text-emerald-400", red: "text-red-400", amber: "text-amber-400", zinc: "text-zinc-200",
  };
  return (
    <div className="bg-zinc-900 border border-zinc-800 px-3 py-2" data-testid={testId}>
      <div className="flex items-center gap-2 text-zinc-500 text-[10px] uppercase tracking-wider">
        {icon} {label}
      </div>
      <div className={cls("text-xl font-mono font-bold mt-0.5", colorMap[color])}>{value}</div>
      {sub && <div className="text-[10px] text-zinc-500 font-mono mt-0.5">{sub}</div>}
      {bar != null && (
        <div className="h-1 bg-zinc-800 mt-1 overflow-hidden">
          <div className={cls("h-full transition-all", barColor)} style={{ width: `${bar}%` }} />
        </div>
      )}
    </div>
  );
};

// ─────────────────────────── Pending Signals (1-click confirm) ──────────────────────────
const PendingSignals = ({ pending, onConfirm, onReject }) => (
  <Panel title="PENDING SIGNALS" icon={<Cpu size={14} />} testId="pending-panel">
    {(!pending || pending.length === 0) && <Empty>No pending signals.</Empty>}
    {pending?.map((p) => (
      <div key={p.id} className="border border-zinc-700 bg-zinc-950 p-3 mb-2" data-testid={`pending-${p.id}`}>
        <div className="flex items-center justify-between mb-2">
          <div className="flex items-center gap-2 font-mono text-sm">
            <span className={cls("font-bold", p.side === "long" ? "text-emerald-400" : "text-red-400")}>
              {p.side === "long" ? <TrendingUp size={14} className="inline" /> : <TrendingDown size={14} className="inline" />} {p.side.toUpperCase()}
            </span>
            <span className="text-zinc-400">{p.strategy}</span>
            <span className="text-zinc-500">·</span>
            <span className="text-amber-400">conf {(p.confidence * 100).toFixed(0)}%</span>
          </div>
          <div className="flex items-center gap-1 text-xs text-zinc-500 font-mono">
            <Clock size={12} /> {p.expires_in_s}s
          </div>
        </div>
        <div className="grid grid-cols-4 gap-2 text-xs font-mono mb-2">
          <Cell label="Entry" value={p.entry?.toFixed(2)} />
          <Cell label="Stop" value={p.stop?.toFixed(2)} color="red" />
          <Cell label="Target" value={p.target?.toFixed(2)} color="emerald" />
          <Cell label="RR / Risk" value={`${p.rr}R · $${p.risk_usd}`} />
        </div>
        <div className="text-[11px] text-zinc-400 italic mb-2 font-mono">{p.reasoning}</div>
        <div className="flex gap-2">
          <button onClick={() => onConfirm(p.id)} data-testid={`confirm-${p.id}`}
                  className="flex-1 bg-emerald-600 hover:bg-emerald-500 text-white px-3 py-1.5 text-xs font-mono uppercase tracking-wider transition flex items-center justify-center gap-1">
            <CheckCircle2 size={14} /> Confirm
          </button>
          <button onClick={() => onReject(p.id)} data-testid={`reject-${p.id}`}
                  className="flex-1 bg-zinc-700 hover:bg-zinc-600 text-zinc-200 px-3 py-1.5 text-xs font-mono uppercase tracking-wider transition flex items-center justify-center gap-1">
            <XCircle size={14} /> Reject
          </button>
        </div>
      </div>
    ))}
  </Panel>
);

// ─────────────────────────── Open Positions ──────────────────────────
const OpenPositions = ({ positions, onPanic }) => (
  <Panel title="OPEN POSITIONS" icon={<Activity size={14} />} actions={
    positions?.length > 0 && (
      <button onClick={onPanic} data-testid="panic-flatten-btn"
              className="bg-red-700 hover:bg-red-600 text-white px-2 py-1 text-[10px] font-mono uppercase flex items-center gap-1">
        <ZapOff size={11} /> Panic
      </button>
    )
  } testId="positions-panel">
    {(!positions || positions.length === 0) && <Empty>Flat.</Empty>}
    {positions?.map((pos) => (
      <div key={pos.id} className="border border-zinc-700 bg-zinc-950 p-3 mb-2 font-mono text-xs" data-testid={`position-${pos.id}`}>
        <div className="flex justify-between mb-1">
          <span className={cls("font-bold", pos.side === "long" ? "text-emerald-400" : "text-red-400")}>
            {pos.side.toUpperCase()} × {pos.qty}
          </span>
          <span className={cls(pos.unrealized >= 0 ? "text-emerald-400" : "text-red-400", "font-bold")}>
            {fmt$(pos.unrealized)}
          </span>
        </div>
        <div className="grid grid-cols-3 gap-2 text-[11px] text-zinc-400">
          <span>Entry {pos.entry?.toFixed(2)}</span>
          <span className="text-red-400">SL {pos.stop?.toFixed(2)}</span>
          <span className="text-emerald-400">TP {pos.target?.toFixed(2)}</span>
        </div>
        <div className="text-[10px] text-zinc-600 mt-1">{pos.strategy}</div>
      </div>
    ))}
  </Panel>
);

// ─────────────────────────── Trade Journal ──────────────────────────
const TradeJournal = ({ trades }) => (
  <Panel title="TRADE JOURNAL" icon={<DollarSign size={14} />} testId="journal-panel">
    {(!trades || trades.length === 0) && <Empty>No trades yet.</Empty>}
    <div className="max-h-96 overflow-y-auto">
      {trades?.slice().reverse().map((t) => (
        <div key={t.id} className="grid grid-cols-6 gap-2 py-1 text-[11px] font-mono border-b border-zinc-900" data-testid={`trade-${t.id}`}>
          <span className="text-zinc-500">{t.exit_ts?.slice(11, 16) || t.entry_ts?.slice(11, 16)}</span>
          <span className={cls(t.side === "long" ? "text-emerald-400" : "text-red-400")}>{t.side?.toUpperCase()}</span>
          <span className="text-zinc-400">{t.qty}c</span>
          <span className="text-zinc-300">{t.entry?.toFixed(2)} → {t.exit?.toFixed(2)}</span>
          <span className={cls(
            t.reason === "target" ? "text-emerald-500" :
            t.reason === "stop" ? "text-red-500" :
            "text-amber-500"
          )}>{t.reason}</span>
          <span className={cls("text-right font-bold", t.pnl >= 0 ? "text-emerald-400" : "text-red-400")}>
            {fmt$(t.pnl)}
          </span>
        </div>
      ))}
    </div>
  </Panel>
);

// ─────────────────────────── Signal Stream (all signals incl. rejected) ──────────────────────────
const SignalStream = ({ signals }) => (
  <Panel title="SIGNAL STREAM" icon={<Activity size={14} />} testId="signals-panel">
    {(!signals || signals.length === 0) && <Empty>Waiting for signals…</Empty>}
    <div className="max-h-80 overflow-y-auto text-[11px] font-mono">
      {signals?.slice().reverse().map((s, i) => {
        const passed = s.governor?.verdict === "pass";
        return (
          <div key={i} className="py-1 border-b border-zinc-900 grid grid-cols-12 gap-2" data-testid={`signal-${i}`}>
            <span className="col-span-2 text-zinc-500">{s.ts?.slice(11, 16)}</span>
            <span className={cls("col-span-1", s.side === "long" ? "text-emerald-400" : "text-red-400")}>{s.side?.toUpperCase()}</span>
            <span className="col-span-2 text-zinc-400">{s.strategy}</span>
            <span className="col-span-1 text-amber-400">{(s.confidence * 100).toFixed(0)}%</span>
            <span className="col-span-2 text-zinc-500">{s.entry?.toFixed(2)}</span>
            <span className={cls("col-span-4", passed ? "text-emerald-500" : "text-red-500")}>
              {passed ? "✓ pass" : `✗ ${(s.governor?.reasons || []).join(", ").slice(0, 50)}`}
            </span>
          </div>
        );
      })}
    </div>
  </Panel>
);

// ─────────────────────────── Replay Controls ──────────────────────────
const ReplayControls = ({ progress, onStart, onStop }) => {
  const [start, setStart] = useState("2024-09-03");
  const [end, setEnd] = useState("2024-09-10");
  const [speed, setSpeed] = useState(120);
  return (
    <Panel title="REPLAY CONTROL" icon={<Play size={14} />} testId="replay-panel">
      <div className="space-y-2 text-xs font-mono">
        <div className="flex items-center gap-2">
          <span className="text-zinc-500">Status:</span>
          <span className={cls(
            progress?.status === "running" ? "text-emerald-400" :
            progress?.status === "complete" ? "text-zinc-400" :
            "text-amber-400"
          )}>
            {progress?.status?.toUpperCase() || "—"}
          </span>
          {progress?.pct != null && (
            <span className="text-zinc-500 ml-auto">{progress.pct}%</span>
          )}
        </div>
        {progress?.pct != null && (
          <div className="h-1 bg-zinc-800 overflow-hidden">
            <div className="h-full bg-emerald-500 transition-all" style={{ width: `${progress.pct}%` }} />
          </div>
        )}
        {progress?.current_ts && (
          <div className="text-zinc-500 text-[10px]">Current bar: {progress.current_ts}</div>
        )}
        <div className="grid grid-cols-3 gap-2 mt-3">
          <label className="text-zinc-500 text-[10px]">START
            <input value={start} onChange={(e) => setStart(e.target.value)} data-testid="replay-start-input"
                   className="w-full mt-0.5 bg-zinc-950 border border-zinc-700 px-1 py-0.5 text-zinc-200" />
          </label>
          <label className="text-zinc-500 text-[10px]">END
            <input value={end} onChange={(e) => setEnd(e.target.value)} data-testid="replay-end-input"
                   className="w-full mt-0.5 bg-zinc-950 border border-zinc-700 px-1 py-0.5 text-zinc-200" />
          </label>
          <label className="text-zinc-500 text-[10px]">SPEED ×
            <input type="number" value={speed} onChange={(e) => setSpeed(+e.target.value)} data-testid="replay-speed-input"
                   className="w-full mt-0.5 bg-zinc-950 border border-zinc-700 px-1 py-0.5 text-zinc-200" />
          </label>
        </div>
        <div className="flex gap-2 mt-2">
          <button onClick={() => onStart({ start, end, speed: +speed, auto_confirm: true })} data-testid="replay-start-btn"
                  className="flex-1 bg-emerald-700 hover:bg-emerald-600 text-white px-2 py-1 uppercase tracking-wider flex items-center justify-center gap-1">
            <Play size={11} /> Start
          </button>
          <button onClick={onStop} data-testid="replay-stop-btn"
                  className="flex-1 bg-zinc-700 hover:bg-zinc-600 text-zinc-200 px-2 py-1 uppercase tracking-wider flex items-center justify-center gap-1">
            <Pause size={11} /> Stop
          </button>
        </div>
      </div>
    </Panel>
  );
};

// ─────────────────────────── Filter Stats ──────────────────────────
const FilterStats = ({ stats }) => {
  const tr = (stats?.take_rate || 0) * 100;
  return (
    <Panel title="LLM FILTER" icon={<Cpu size={14} />} testId="filter-panel">
      <div className="grid grid-cols-3 gap-2 text-xs font-mono">
        <Cell label="Seen" value={stats?.signals_seen || 0} />
        <Cell label="Kept" value={stats?.kept || 0} color="emerald" />
        <Cell label="Skipped" value={stats?.skipped || 0} color="zinc" />
        <Cell label="Take Rate" value={fmtPct(tr)} color="amber" />
        <Cell label="LLM Calls" value={stats?.llm_calls || 0} />
        <Cell label="Cache Hits" value={stats?.llm_cache_hits || 0} />
      </div>
      {stats?.size_breakdown && (
        <div className="mt-2 text-[10px] text-zinc-500 font-mono">
          Sizes: 1c={stats.size_breakdown["1c"]} · 2c={stats.size_breakdown["2c"]} · 2c-wide={stats.size_breakdown["2c_wide"]}
        </div>
      )}
    </Panel>
  );
};

// ─────────────────────────── Campaign Panel ──────────────────────────
const CampaignPanel = ({ progress, onStart, onStop, onReport, onAggregate, patterns }) => {
  const [start, setStart] = useState("2025-12-01");
  const [end, setEnd] = useState("2025-12-31");
  const [minConf, setMinConf] = useState(0.7);
  const days = progress?.days_detail || [];
  const outcomeColor = {
    pass: "text-emerald-400", bust: "text-red-400",
    timeout: "text-amber-400", pending: "text-zinc-400",
  }[progress?.apex_outcome || "pending"];
  return (
    <Panel title="CAMPAIGN (STEP 8 PAPER TRADE)" icon={<Target size={14} />} testId="campaign-panel" actions={
      <span className={cls("text-[10px] uppercase font-mono", outcomeColor)}>
        {progress?.apex_outcome ? progress.apex_outcome : "—"}
      </span>
    }>
      <div className="space-y-2 text-xs font-mono">
        <div className="grid grid-cols-3 gap-2">
          <label className="text-zinc-500 text-[10px]">START
            <input value={start} onChange={(e) => setStart(e.target.value)} data-testid="campaign-start-input"
                   className="w-full mt-0.5 bg-zinc-950 border border-zinc-700 px-1 py-0.5 text-zinc-200" />
          </label>
          <label className="text-zinc-500 text-[10px]">END
            <input value={end} onChange={(e) => setEnd(e.target.value)} data-testid="campaign-end-input"
                   className="w-full mt-0.5 bg-zinc-950 border border-zinc-700 px-1 py-0.5 text-zinc-200" />
          </label>
          <label className="text-zinc-500 text-[10px]">MIN CONF
            <input type="number" step="0.05" value={minConf} onChange={(e) => setMinConf(+e.target.value)} data-testid="campaign-conf-input"
                   className="w-full mt-0.5 bg-zinc-950 border border-zinc-700 px-1 py-0.5 text-zinc-200" />
          </label>
        </div>
        <div className="flex gap-2">
          <button onClick={() => onStart({ start, end, min_confidence: +minConf })} data-testid="campaign-start-btn"
                  className="flex-1 bg-amber-700 hover:bg-amber-600 text-white px-2 py-1 uppercase">Start Campaign</button>
          <button onClick={onStop} data-testid="campaign-stop-btn"
                  className="bg-zinc-700 hover:bg-zinc-600 text-zinc-200 px-2 py-1 uppercase">Stop</button>
        </div>
        <div className="flex items-center justify-between text-[11px] mt-2 px-1">
          <span className="text-zinc-500">Status</span>
          <span className={cls(
            progress?.status === "running" ? "text-emerald-400 animate-pulse" :
            progress?.status === "complete" ? "text-zinc-300" : "text-amber-400"
          )}>{progress?.status?.toUpperCase() || "—"}</span>
        </div>
        <div className="flex items-center justify-between text-[11px] px-1">
          <span className="text-zinc-500">Days run</span>
          <span className="text-zinc-300">{progress?.days_completed || 0}</span>
        </div>
        <div className="flex items-center justify-between text-[11px] px-1">
          <span className="text-zinc-500">Cumulative P&L</span>
          <span className={cls((progress?.cum_pnl || 0) >= 0 ? "text-emerald-400" : "text-red-400", "font-bold")}>
            {fmt$(progress?.cum_pnl)}
          </span>
        </div>
        {days.length > 0 && (
          <div className="mt-2">
            <div className="text-[10px] text-zinc-500 uppercase mb-1">Day P&L sparkline</div>
            <div className="flex items-end gap-0.5 h-8">
              {days.map((d) => {
                const max = Math.max(...days.map(x => Math.abs(x.daily_pnl) || 1));
                const h = Math.min(100, Math.abs(d.daily_pnl) / max * 100);
                return (
                  <div key={d.day} className="flex-1 flex flex-col-reverse" title={`${d.day}: ${fmt$(d.daily_pnl)}`}>
                    <div className={cls(d.daily_pnl >= 0 ? "bg-emerald-500" : "bg-red-500", "rounded-sm")}
                         style={{ height: `${h}%` }} />
                  </div>
                );
              })}
            </div>
          </div>
        )}
        <div className="flex gap-2 mt-2">
          <button onClick={onReport} data-testid="campaign-report-btn"
                  className="flex-1 bg-zinc-800 hover:bg-zinc-700 text-zinc-200 px-2 py-1 uppercase text-[10px]">
            View Report
          </button>
          <button onClick={onAggregate} data-testid="patterns-aggregate-btn"
                  className="flex-1 bg-blue-800 hover:bg-blue-700 text-zinc-200 px-2 py-1 uppercase text-[10px]">
            Aggregate Patterns
          </button>
        </div>
        {patterns?.patterns?.length > 0 && (
          <div className="mt-2 border-t border-zinc-800 pt-2">
            <div className="text-[10px] text-zinc-500 uppercase mb-1">Top patterns ({patterns.patterns.length})</div>
            {patterns.patterns.slice(0, 3).map((p, i) => (
              <div key={i} className="text-[11px] mb-1" data-testid={`pattern-${i}`}>
                <span className="text-amber-400">{p.title}</span>
                <span className="text-zinc-500"> ×{p.frequency} · </span>
                <span className={cls(
                  p.impact === "high" ? "text-emerald-400" :
                  p.impact === "medium" ? "text-amber-400" : "text-zinc-400"
                )}>{p.impact}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </Panel>
  );
};


// ─────────────────────────── EOD Journal Analyst ──────────────────────────
const JournalPanel = ({ review, onGenerate, generating }) => (
  <Panel title="EOD JOURNAL (CLAUDE)" icon={<Activity size={14} />} actions={
    <button onClick={onGenerate} disabled={generating} data-testid="journal-generate-btn"
            className="bg-amber-700 hover:bg-amber-600 disabled:opacity-50 text-white px-2 py-1 text-[10px] font-mono uppercase">
      {generating ? "Generating…" : "Generate"}
    </button>
  } testId="journal-analyst-panel">
    {!review && <Empty>No review yet. Click GENERATE to ask Claude.</Empty>}
    {review && (
      <pre className="text-[11px] font-mono text-zinc-300 whitespace-pre-wrap leading-relaxed max-h-72 overflow-y-auto" data-testid="journal-content">
        {review}
      </pre>
    )}
  </Panel>
);

// ─────────────────────────── Generic UI Atoms ──────────────────────────
const Panel = ({ title, icon, children, actions, testId }) => (
  <div className="border border-zinc-800 bg-zinc-900" data-testid={testId}>
    <div className="flex items-center justify-between px-3 py-1.5 bg-zinc-950 border-b border-zinc-800">
      <div className="flex items-center gap-2 text-zinc-400 text-[11px] uppercase tracking-widest font-mono">
        {icon} {title}
      </div>
      {actions}
    </div>
    <div className="p-3">{children}</div>
  </div>
);

const Cell = ({ label, value, color = "zinc" }) => {
  const colorMap = { emerald: "text-emerald-400", red: "text-red-400", amber: "text-amber-400", zinc: "text-zinc-200" };
  return (
    <div>
      <div className="text-[10px] text-zinc-500 uppercase tracking-wider">{label}</div>
      <div className={cls("font-bold", colorMap[color])}>{value ?? "—"}</div>
    </div>
  );
};

const Empty = ({ children }) => (
  <div className="text-center text-zinc-600 text-xs font-mono py-4 italic">{children}</div>
);

// ─────────────────────────── App ──────────────────────────
function App() {
  const [snapshot, setSnapshot] = useState(null);
  const [signals, setSignals] = useState([]);
  const [compliance, setCompliance] = useState(null);
  const [trades, setTrades] = useState([]);
  const [journal, setJournal] = useState(null);
  const [genJournal, setGenJournal] = useState(false);

  const fetchAll = useCallback(async () => {
    try {
      const [s, sig, tr, camp] = await Promise.all([
        axios.get(`${API}/snapshot`),
        axios.get(`${API}/signals?limit=40`),
        axios.get(`${API}/trades?limit=80`),
        axios.get(`${API}/campaign/progress`),
      ]);
      setSnapshot(s.data);
      setSignals(sig.data.signals || []);
      setTrades(tr.data.trades || []);
      setCampaign(camp.data);
    } catch (e) { /* server still starting */ }
  }, []);

  useEffect(() => {
    axios.get(`${API}/compliance`).then((r) => setCompliance(r.data)).catch(() => {});
    axios.get(`${API}/journal/latest`).then((r) => setJournal(r.data.review)).catch(() => {});
    axios.get(`${API}/patterns/latest`).then((r) => setPatterns(r.data)).catch(() => {});
    fetchAll();
    const id = setInterval(fetchAll, 2000);
    return () => clearInterval(id);
  }, [fetchAll]);

  const handleConfirm = async (id) => { await axios.post(`${API}/signal/${id}/confirm`); fetchAll(); };
  const handleReject = async (id) => { await axios.post(`${API}/signal/${id}/reject`); fetchAll(); };
  const handlePanic = async () => {
    if (window.confirm("PANIC FLATTEN — close all positions and lock account?")) {
      await axios.post(`${API}/panic`); fetchAll();
    }
  };
  const handleReplayStart = async (cfg) => { await axios.post(`${API}/replay/start`, cfg); fetchAll(); };
  const handleReplayStop = async () => { await axios.post(`${API}/replay/stop`); fetchAll(); };
  const handleGenerateJournal = async () => {
    setGenJournal(true);
    try {
      const r = await axios.post(`${API}/journal/generate`);
      setJournal(r.data.review || "(empty)");
    } catch (e) {
      setJournal("Error: " + (e?.response?.data?.error || e.message));
    } finally {
      setGenJournal(false);
    }
  };
  const handleCampaignStart = async (cfg) => { await axios.post(`${API}/campaign/start`, cfg); fetchAll(); };
  const handleCampaignStop = async () => { await axios.post(`${API}/campaign/stop`); fetchAll(); };
  const handleCampaignReport = async () => {
    const r = await axios.get(`${API}/campaign/report`);
    setReportModal(r.data.report || "(no report yet)");
  };
  const handleAggregatePatterns = async () => {
    const r = await axios.post(`${API}/patterns/aggregate`);
    setPatterns(r.data);
  };

  return (
    <div className="min-h-screen bg-black text-zinc-200 font-sans" data-testid="app-root">
      <ComplianceBanner data={compliance} />
      <GaugeRow gov={snapshot?.governor} last_price={snapshot?.last_price} />

      <div className="grid grid-cols-12 gap-3 p-3">
        <div className="col-span-4 space-y-3">
          <PendingSignals pending={snapshot?.pending_signals} onConfirm={handleConfirm} onReject={handleReject} />
          <OpenPositions positions={snapshot?.open_positions} onPanic={handlePanic} />
        </div>
        <div className="col-span-5 space-y-3">
          <SignalStream signals={signals} />
          <TradeJournal trades={trades} />
        </div>
        <div className="col-span-3 space-y-3">
          <CampaignPanel progress={campaign} onStart={handleCampaignStart} onStop={handleCampaignStop} onReport={handleCampaignReport} onAggregate={handleAggregatePatterns} patterns={patterns} />
          <ReplayControls progress={snapshot?.replay} onStart={handleReplayStart} onStop={handleReplayStop} />
          <FilterStats stats={snapshot?.filter_stats} />
          <JournalPanel review={journal} onGenerate={handleGenerateJournal} generating={genJournal} />
          {snapshot?.governor?.profit_target_hit && (
            <div className="border-2 border-emerald-500 bg-emerald-950/40 p-3 text-emerald-300 font-mono text-xs flex items-start gap-2" data-testid="target-hit-banner">
              <CheckCircle2 size={20} />
              <div>
                <div className="font-bold uppercase">$3K Target Hit!</div>
                <div className="text-emerald-400/70 mt-1">System locked. Eval ready for PA activation.</div>
              </div>
            </div>
          )}
          {snapshot?.governor?.kill_switch && (
            <div className="border-2 border-red-500 bg-red-950/40 p-3 text-red-300 font-mono text-xs flex items-start gap-2" data-testid="kill-switch-banner">
              <AlertTriangle size={20} />
              <div>
                <div className="font-bold uppercase">Kill Switch Active</div>
                <div className="text-red-400/70 mt-1">Trading halted. Reset required.</div>
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="px-3 py-2 text-[10px] text-zinc-600 font-mono border-t border-zinc-900 flex justify-between">
        <span>apex-mnq-bot · paper-replay mode · last update {snapshot?.last_bar_ts || "—"}</span>
        <span>R: {fmt$(snapshot?.governor?.realized_pnl)} · Trades: {snapshot?.governor?.trades_today || 0}</span>
      </div>

      {reportModal && (
        <div className="fixed inset-0 bg-black/80 z-50 flex items-center justify-center p-4" onClick={() => setReportModal(null)} data-testid="report-modal">
          <div className="bg-zinc-900 border border-zinc-700 max-w-5xl w-full max-h-[90vh] overflow-y-auto p-6" onClick={(e) => e.stopPropagation()}>
            <div className="flex justify-between items-center mb-4 border-b border-zinc-800 pb-2">
              <h2 className="text-lg font-bold text-amber-400 font-mono">CAMPAIGN REPORT</h2>
              <button onClick={() => setReportModal(null)} data-testid="close-report-btn"
                      className="text-zinc-400 hover:text-white text-xl">×</button>
            </div>
            <pre className="text-xs font-mono text-zinc-200 whitespace-pre-wrap">{reportModal}</pre>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
