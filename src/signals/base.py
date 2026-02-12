from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class SignalDecision:
    want_position: bool
    strength: float = 1.0
    meta: Optional[Dict[str, Any]] = None


class SignalProvider:
    def update(self, ts_ms: int, symbol: str, features: Any) -> SignalDecision:
        raise NotImplementedError
