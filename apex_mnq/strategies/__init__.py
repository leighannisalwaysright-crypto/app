"""Strategy registry — single source of truth for available strategies."""
from .base import Signal, Side, Strategy, StrategyState, round_to_tick
from .orb import ORBStrategy
from .vwap_continuation import VWAPContinuationStrategy
from .vwap_fade import VWAPFadeStrategy
from .ib_break import IBBreakStrategy

REGISTRY = {
    ORBStrategy.name: ORBStrategy,
    VWAPContinuationStrategy.name: VWAPContinuationStrategy,
    VWAPFadeStrategy.name: VWAPFadeStrategy,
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
    "ORBStrategy", "VWAPContinuationStrategy", "VWAPFadeStrategy", "IBBreakStrategy",
    "REGISTRY", "make_strategy", "all_strategies",
]
