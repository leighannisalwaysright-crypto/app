"""
TradersPost webhook client (STUB — DISABLED BY DEFAULT).

When the user is ready to go live, set TRADING_MODE=EVAL and provide
TRADERSPOST_WEBHOOK_URL. Until then this client logs to stdout and returns mock IDs.

Reference: https://docs.traderspost.io/docs/core-concepts/signals/webhooks
"""
from __future__ import annotations
import os
import logging
import httpx
from dataclasses import dataclass
from typing import Optional
from apex_mnq.strategies import Signal, Side

logger = logging.getLogger(__name__)


@dataclass
class TradersPostClient:
    webhook_url: Optional[str] = None
    enabled: bool = False
    timeout_s: float = 10.0

    @classmethod
    def from_env(cls) -> "TradersPostClient":
        url = os.environ.get("TRADERSPOST_WEBHOOK_URL")
        return cls(webhook_url=url, enabled=bool(url))

    def send_bracket(self, signal: Signal) -> dict:
        """Send a bracket order JSON payload to TradersPost.

        Payload schema follows TradersPost docs:
          { ticker, action: 'buy'|'sell', quantity, orderType, takeProfit, stopLoss }
        """
        action = "buy" if signal.side == Side.LONG else "sell"
        payload = {
            "ticker": "MNQ",
            "action": action,
            "quantity": signal.contracts,
            "orderType": "market",
            "takeProfit": {"limitPrice": signal.target_price},
            "stopLoss": {"type": "stop", "stopPrice": signal.stop_price},
            # signal metadata for journaling
            "signalSource": "apex-mnq-bot",
            "rationale": signal.rationale[:200],
        }
        if not self.enabled:
            logger.info("[TradersPost STUB] would send: %s", payload)
            return {"status": "stub", "payload": payload, "id": "stub-" + signal.strategy}
        try:
            with httpx.Client(timeout=self.timeout_s) as client:
                r = client.post(self.webhook_url, json=payload)
                r.raise_for_status()
                return {"status": "ok", "response": r.text[:400], "payload": payload}
        except Exception as e:
            logger.error("TradersPost webhook failed: %s", e)
            return {"status": "error", "error": str(e), "payload": payload}
