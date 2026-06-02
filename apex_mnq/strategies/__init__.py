"""Strategy registry — single source of truth for available strategies."""
from .base import Signal, Side, Strategy, StrategyState, round_to_tick
from .orb import ORBStrategy
from .vwap_continuation import VWAPContinuationStrategy
from .ib_break import IBBreakStrategy

# PRODUCTION REGISTRY: vwap_continuation is the only standalone-positive strategy.
# Others kept for research/iteration but excluded from live composite.
REGISTRY = {
    VWAPContinuationStrategy.name: VWAPContinuationStrategy,
}

# Research-only — accessible via REGISTRY_ALL for experimentation
REGISTRY_ALL = {
    ORBStrategy.name: ORBStrategy,
    VWAPContinuationStrategy.name: VWAPContinuationStrategy,
    IBBreakStrategy.name: IBBreakStrategy,
}


def make_strategy(name: str):
    if name not in REGISTRY:
        raise KeyError(f"Unknown strategy '{name}'. Available: {list(REGISTRY)}")
    return REGISTRY[name]()


def all_strategies() -> list:
    return [cls() for cls in REGISTRY.values()]


__all__ = [
    "Signal", "Side", "Strategy", "StrategyState", "round_to_tick",
    "ORBStrategy", "VWAPContinuationStrategy", "IBBreakStrategy",
    "REGISTRY", "make_strategy", "all_strategies",
]
