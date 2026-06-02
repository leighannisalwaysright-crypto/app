"""
Apex MNQ Trading System — FastAPI backend.

Exposes the LiveEngine + ReplayDriver via REST endpoints for the React UI:
  GET  /api/health
  GET  /api/snapshot           — live engine state (governor + positions + pending)
  GET  /api/signals?limit=N    — recent signal log
  POST /api/replay/start       — start a replay session
  POST /api/replay/stop        — stop the current replay
  GET  /api/replay/progress    — current replay progress
  POST /api/signal/{id}/confirm
  POST /api/signal/{id}/reject
  POST /api/panic
  GET  /api/compliance         — current compliance contract values

Auto-runs ONE replay session at startup (date range from env or defaults) so
the dashboard has data to show immediately. User can start/stop additional
sessions from the UI.
"""
from __future__ import annotations
import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timezone

# Ensure apex_mnq is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI, APIRouter, HTTPException
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from pydantic import BaseModel

load_dotenv(Path(__file__).parent / ".env")

from apex_mnq.live import LiveEngine, ReplayDriver, CampaignRunner
from apex_mnq.llm import LLMTradeFilterV2, build_default_composite, journal_analyst, pattern_aggregator
from apex_mnq.risk import RiskGovernor
from apex_mnq.execution import PaperBroker

logger = logging.getLogger(__name__)


# ─────────────────────────── Global state ──────────────────────────────
class AppState:
    engine: LiveEngine = None
    replay: ReplayDriver = None
    campaign: CampaignRunner = None
    last_started: dict = {}


state = AppState()


def make_engine() -> LiveEngine:
    governor = RiskGovernor()
    broker = PaperBroker()
    base = build_default_composite()
    filt = LLMTradeFilterV2(base, min_confidence=0.7, use_cache=True)
    engine = LiveEngine(governor=governor, broker=broker, filter=filt,
                        require_confirm=True, auto_confirm=False)
    return engine


# ─────────────────────────── App + lifespan ──────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    state.engine = make_engine()
    # Auto-start a replay on a recent month so the dashboard has data immediately
    try:
        state.replay = ReplayDriver(
            state.engine,
            start=os.environ.get("REPLAY_START", "2024-09-03"),
            end=os.environ.get("REPLAY_END", "2024-09-10"),
            speed=float(os.environ.get("REPLAY_SPEED", "120")),
            rth_only=True,
        )
        # Auto-confirm signals in replay so we see actual trade flow without human clicks
        state.engine.auto_confirm = True
        state.replay.start_background()
        state.last_started = {
            "start": state.replay.start,
            "end": state.replay.end,
            "speed": state.replay.speed,
        }
        logger.info("Replay auto-started %s → %s @ %sx", state.replay.start, state.replay.end, state.replay.speed)
    except Exception as e:
        logger.exception("Failed to auto-start replay: %s", e)
    yield
    if state.replay:
        state.replay.stop()


app = FastAPI(title="Apex MNQ Bot", lifespan=lifespan)
api = APIRouter(prefix="/api")


# ─────────────────────────── Models ──────────────────────────────
class ReplayStartReq(BaseModel):
    start: str = "2024-09-03"
    end: str = "2024-09-10"
    speed: float = 120.0
    auto_confirm: bool = True


class CampaignStartReq(BaseModel):
    start: str = "2025-12-01"
    end: str = "2025-12-31"
    min_confidence: float = 0.7


# ─────────────────────────── Endpoints ──────────────────────────────
@api.get("/")
async def root():
    return {"app": "apex-mnq-bot", "status": "ok"}


@api.get("/health")
async def health():
    return {
        "ok": True,
        "engine_ready": state.engine is not None,
        "replay_status": state.replay.status if state.replay else "none",
    }


@api.get("/snapshot")
async def snapshot():
    if not state.engine:
        raise HTTPException(503, "engine not ready")
    snap = state.engine.snapshot()
    if state.replay:
        snap["replay"] = state.replay.progress()
    snap["filter_stats"] = state.engine.filter.summary() if state.engine.filter else {}
    return snap


@api.get("/signals")
async def signals(limit: int = 30):
    if not state.engine:
        raise HTTPException(503, "engine not ready")
    return {"signals": state.engine.recent_signals(limit)}


@api.get("/trades")
async def trades(limit: int = 50):
    if not state.engine:
        raise HTTPException(503, "engine not ready")
    return {"trades": state.engine.trade_log[-limit:]}


@api.get("/violations")
async def violations(limit: int = 50):
    if not state.engine:
        raise HTTPException(503, "engine not ready")
    return {"violations": state.engine.governor.violations[-limit:]}


@api.get("/compliance")
async def compliance():
    g = state.engine.governor if state.engine else RiskGovernor()
    return {
        "account": "APEX-600014-01",
        "product": "50k Tradovate EOD Trail",
        "profit_target": g.profit_target,
        "trailing_dd": g.trailing_dd,
        "max_risk_per_trade": g.max_risk_per_trade,
        "daily_stop_loss": g.daily_stop_loss,
        "max_trades_per_day": g.max_trades_per_day,
        "max_concurrent_positions": g.max_concurrent_positions,
        "eval_expires": "2026-06-22",
        "mode": "paper-replay",
    }


@api.post("/replay/start")
async def replay_start(req: ReplayStartReq):
    if state.replay and state.replay.status == "running":
        return {"error": "replay already running", "status": state.replay.progress()}
    state.engine = make_engine()
    state.engine.auto_confirm = req.auto_confirm
    state.replay = ReplayDriver(state.engine, start=req.start, end=req.end,
                                speed=req.speed, rth_only=True)
    state.replay.start_background()
    state.last_started = {"start": req.start, "end": req.end, "speed": req.speed}
    return {"ok": True, "progress": state.replay.progress()}


@api.post("/replay/stop")
async def replay_stop():
    if not state.replay:
        return {"error": "no replay"}
    state.replay.stop()
    return {"ok": True}


@api.get("/replay/progress")
async def replay_progress():
    if not state.replay:
        return {"status": "none"}
    return state.replay.progress()


@api.post("/signal/{pending_id}/confirm")
async def signal_confirm(pending_id: str):
    if not state.engine:
        raise HTTPException(503, "engine not ready")
    return state.engine.confirm(pending_id)


@api.post("/signal/{pending_id}/reject")
async def signal_reject(pending_id: str):
    if not state.engine:
        raise HTTPException(503, "engine not ready")
    return state.engine.reject(pending_id)


@api.post("/panic")
async def panic():
    if not state.engine:
        raise HTTPException(503, "engine not ready")
    return state.engine.panic_flatten()


@api.post("/journal/generate")
async def journal_generate(day: str = ""):
    """Generate (or regenerate) an EOD coaching review for a given day.

    If 'day' is empty, uses the last bar's day from the engine.
    """
    if not state.engine:
        raise HTTPException(503, "engine not ready")
    target_day = day or (state.engine.last_bar_ts and
                         state.engine.last_bar_ts.astimezone().date().isoformat())
    if not target_day:
        return {"error": "no_day_available"}

    # Filter trades + signals to this day
    trades = [t for t in state.engine.trade_log
              if t.get("ts", "").startswith(target_day)]
    signals = [s for s in state.engine.signal_log
               if s.get("ts", "").startswith(target_day)]
    gov_state = state.engine.governor.snapshot()
    fstats = state.engine.filter.summary() if state.engine.filter else {}
    review = await journal_analyst.generate_and_save(target_day, trades, signals, gov_state, fstats)
    return {"day": target_day, "review": review, "trades": len(trades), "signals": len(signals)}


@api.get("/journal/latest")
async def journal_latest():
    txt = journal_analyst.load_latest()
    return {"review": txt}


@api.get("/journal/day/{day}")
async def journal_day(day: str):
    txt = journal_analyst.load_for_day(day)
    return {"day": day, "review": txt}


# ─────────────────────────── Campaign endpoints ──────────────────────────
@api.post("/campaign/start")
async def campaign_start(req: CampaignStartReq):
    if state.campaign and state.campaign.status == "running":
        return {"error": "campaign already running", "progress": state.campaign.progress()}
    state.campaign = CampaignRunner(
        start=req.start, end=req.end, min_confidence=req.min_confidence,
    )
    # Replace the dashboard engine pointer so the UI reflects campaign state
    state.engine = state.campaign.engine
    state.campaign.start_background()
    return {"ok": True, "progress": state.campaign.progress()}


@api.post("/campaign/stop")
async def campaign_stop():
    if not state.campaign:
        return {"error": "no campaign"}
    state.campaign.stop()
    return {"ok": True}


@api.get("/campaign/progress")
async def campaign_progress():
    if not state.campaign:
        return {"status": "none"}
    p = state.campaign.progress()
    p["days_detail"] = [
        {
            "day": d.day, "trades": d.trades, "signals_seen": d.signals_seen,
            "daily_pnl": d.daily_pnl, "cum_pnl": d.cum_pnl,
            "win_rate": d.win_rate, "dd_headroom": d.dd_headroom,
        }
        for d in state.campaign.days_completed
    ]
    return p


@api.get("/campaign/report")
async def campaign_report():
    if not state.campaign or not state.campaign.final_report:
        return {"report": None}
    return {"report": state.campaign.final_report, "outcome": state.campaign.apex_outcome}


# ─────────────────────────── Pattern aggregator ──────────────────────────
@api.post("/patterns/aggregate")
async def patterns_aggregate():
    out = await pattern_aggregator.aggregate_patterns()
    return out


@api.get("/patterns/latest")
async def patterns_latest():
    out = pattern_aggregator.load_latest_patterns()
    return out or {"patterns": [], "meta_observation": "not aggregated yet"}


# Mount
app.include_router(api)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
