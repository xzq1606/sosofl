from __future__ import annotations

from dataclasses import dataclass

from src.features.options_expiry import OptionsExpiryFeature
from src.signals.base import SignalDecision, SignalProvider


@dataclass(frozen=True)
class OptionsExpiryOverlayConfig:
    expiry_window_hours: float = 48.0
    reduce_risk_on_window: bool = True
    max_notional_multiplier_on_window: float = 0.6
    leverage_multiplier_on_window: float = 0.8
    stop_tighten_multiplier_on_window: float = 1.2
    enable_gating: bool = True
    gating_logic: str = "any"
    min_abs_return_1h_for_action: float = 0.01
    min_range_1h_for_action: float = 0.0
    min_abs_funding_z_for_action: float = 0.0
    enhance_risk_on_window: bool = False
    max_notional_multiplier_on_window_enhance: float = 1.2
    leverage_multiplier_on_window_enhance: float = 1.1


class OptionsExpiryRiskOverlay(SignalProvider):
    def __init__(self, cfg: OptionsExpiryOverlayConfig):
        self.cfg = cfg

    def update(self, ts_ms: int, symbol: str, features) -> SignalDecision:
        expiry: OptionsExpiryFeature | None = None
        abs_return_1h = 0.0
        range_1h = 0.0
        abs_funding_z = 0.0
        if isinstance(features, OptionsExpiryFeature):
            expiry = features
        elif isinstance(features, dict):
            v = features.get("expiry", None)
            if isinstance(v, OptionsExpiryFeature):
                expiry = v
            try:
                abs_return_1h = float(features.get("abs_return_1h", 0.0) or 0.0)
            except Exception:
                abs_return_1h = 0.0
            try:
                range_1h = float(features.get("range_1h", 0.0) or 0.0)
            except Exception:
                range_1h = 0.0
            try:
                abs_funding_z = abs(float(features.get("funding_z", 0.0) or 0.0))
            except Exception:
                abs_funding_z = 0.0

        if expiry is None:
            return SignalDecision(want_position=False, strength=0.0, meta={"error": "missing_expiry_feature"})

        in_window = bool(expiry.in_window) and abs(float(expiry.hours_to_expiry)) <= float(self.cfg.expiry_window_hours)
        want = bool(in_window)
        strength = 0.0
        meta = {
            "hours_to_expiry": float(expiry.hours_to_expiry),
            "is_expiry_day": bool(expiry.is_expiry_day),
            "expiry_label": str(expiry.expiry_label),
            "product_type": str(expiry.product_type),
            "in_window": bool(in_window),
            "abs_return_1h": float(abs_return_1h),
            "range_1h": float(range_1h),
            "abs_funding_z": float(abs_funding_z),
            "max_notional_multiplier": 1.0,
            "leverage_multiplier": 1.0,
            "stop_tighten_multiplier": 1.0,
            "gating": {"enabled": bool(self.cfg.enable_gating), "logic": str(self.cfg.gating_logic), "passed": True},
        }
        if not want:
            return SignalDecision(want_position=False, strength=0.0, meta=meta)

        if self.cfg.enable_gating:
            min_absret = float(self.cfg.min_abs_return_1h_for_action)
            min_range = float(self.cfg.min_range_1h_for_action)
            min_funding = float(self.cfg.min_abs_funding_z_for_action)

            en_absret = min_absret > 0.0
            en_range = min_range > 0.0
            en_funding = min_funding > 0.0

            cond_absret = bool(en_absret) and (float(abs_return_1h) >= float(min_absret))
            cond_range = bool(en_range) and (float(range_1h) >= float(min_range))
            cond_funding = bool(en_funding) and (float(abs_funding_z) >= float(min_funding))
            logic = str(self.cfg.gating_logic or "any").strip().lower()
            if logic not in {"any", "all"}:
                logic = "any"
            enabled_conds = [cond_absret, cond_range, cond_funding]
            any_enabled = bool(en_absret or en_range or en_funding)
            if not any_enabled:
                passed = True
            else:
                passed = any(enabled_conds) if logic == "any" else all(enabled_conds)
            meta["gating"] = {
                "enabled": True,
                "logic": logic,
                "passed": bool(passed),
                "abs_return_1h": float(abs_return_1h),
                "min_abs_return_1h_for_action": float(min_absret),
                "abs_return_1h_enabled": bool(en_absret),
                "range_1h": float(range_1h),
                "min_range_1h_for_action": float(min_range),
                "range_1h_enabled": bool(en_range),
                "abs_funding_z": float(abs_funding_z),
                "min_abs_funding_z_for_action": float(min_funding),
                "abs_funding_z_enabled": bool(en_funding),
            }

        if bool(self.cfg.enhance_risk_on_window) and bool((meta.get("gating", {}) or {}).get("passed", True)):
            meta["max_notional_multiplier"] = float(self.cfg.max_notional_multiplier_on_window_enhance)
            meta["leverage_multiplier"] = float(self.cfg.leverage_multiplier_on_window_enhance)
            strength = 2.0
        elif bool(self.cfg.reduce_risk_on_window):
            meta["max_notional_multiplier"] = float(self.cfg.max_notional_multiplier_on_window)
            meta["leverage_multiplier"] = float(self.cfg.leverage_multiplier_on_window)
            meta["stop_tighten_multiplier"] = float(self.cfg.stop_tighten_multiplier_on_window)
            strength = 1.0
        return SignalDecision(want_position=True, strength=float(strength), meta=meta)
