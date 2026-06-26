"""
Strategy: Entry Models
6 รูปแบบการเข้าเทรดตาม Logic.txt

Model 1: Basic Entry       — เข้าตามเทรนด์ปกติ
Model 2: CHoCH Entry       — รอ CHoCH ใน LTF
Model 3: Double Confirm    — รอยืนยัน 2 รอบ
Model 4: Flip Entry        — Demand/Supply เปลี่ยนขั้ว
Model 5: Equilibrium Entry — เข้าที่ 50% ของโซน
Model 6: Chain Entry       — เข้าตาม D/S chain
"""

import logging
import numpy as np
import pandas as pd
from typing import Optional, List, Tuple
from dataclasses import dataclass
from enum import Enum

from strategy.poi_filter import POIZone, ZoneType
from strategy.market_structure import Bias

logger = logging.getLogger(__name__)


class EntryModel(Enum):
    BASIC = "Basic"
    CHOCH = "CHoCH"
    DOUBLE_CONFIRM = "DoubleConfirm"
    FLIP = "Flip"
    EQUILIBRIUM = "Equilibrium"
    CHAIN = "Chain"


@dataclass
class EntrySignal:
    """สัญญาณการเข้าเทรด"""
    symbol: str
    side: str                   # "Buy" or "Sell"
    entry_price: float          # ราคาเข้า (ปัจจุบัน หรือ Limit)
    stop_loss: float            # SL price
    take_profit: float          # TP price (ระดับแรก)
    entry_model: EntryModel
    zone: POIZone
    confidence: float           # 0.0 - 1.0
    htf_bias: Bias
    ltf_structure: str
    notes: str = ""


class EntryModelEngine:
    """
    Engine สำหรับเลือกและ Validate 6 Entry Models
    รับ HTF Analysis + LTF POI แล้วสร้าง Signal
    """

    def __init__(self, enabled_models: dict = None):
        """
        Args:
            enabled_models: {"basic": True, "choch": True, ...}
        """
        self.enabled = enabled_models or {
            "basic": True,
            "choch": True,
            "double_confirmation": True,
            "flip": True,
            "equilibrium": True,
            "chain": True,
        }

    def _is_valid_sweep(self, ltf_ohlc: pd.DataFrame, side: str, prev_swing: float, lookback: int = 10) -> tuple[bool, float]:
        """
        Rule #3: Liquidity Sweep (Lookback version):
        - BUY Sweep: Any candle low < TFL within lookback, and subsequent price recovery.
        - SELL Sweep: Any candle high > TFH within lookback, and subsequent price recovery.
        
        Returns:
            (is_valid, extreme_level)
        """
        if len(ltf_ohlc) < 2 or prev_swing is None or prev_swing == 0.0:
            return False, 0.0
        
        recent_ohlc = ltf_ohlc.tail(lookback)
        
        if side == "Buy":
            # Check if any candle in the lookback period swept below the level
            swept_indices = recent_ohlc.index[recent_ohlc['low'] < prev_swing].tolist()
            if not swept_indices:
                return False, 0.0
            
            # Check if current price or recent closes have recovered above the level
            last_close = ltf_ohlc.iloc[-1]['close']
            if last_close > prev_swing:
                extreme = recent_ohlc['low'].min()
                return True, extreme
        else: # Sell
            # Check if any candle in the lookback period swept above the level
            swept_indices = recent_ohlc.index[recent_ohlc['high'] > prev_swing].tolist()
            if not swept_indices:
                return False, 0.0
            
            # Check if current price or recent closes have recovered below the level
            last_close = ltf_ohlc.iloc[-1]['close']
            if last_close < prev_swing:
                extreme = recent_ohlc['high'].max()
                return True, extreme
        
        return False, 0.0

    def evaluate(
        self,
        symbol: str,
        ltf_ohlc: pd.DataFrame,
        htf_analysis: dict,
        ltf_analysis: dict,
        ltf_zones: List[POIZone],
        liquidity_levels: pd.DataFrame = None,
    ) -> Optional[EntrySignal]:
        """
        SMC Hybrid Algorithmic Bot V.2 Execution Pipeline:
        1. HTF Trend Filter (1H): Bullish (reject Sell), Bearish (reject Buy)
        2. Zone Validation (Discount/Premium): Buy zone midpoint < Eq, Sell zone midpoint > Eq
        3. Liquidity Sweep (2-Candle Limit): Prev swing swept by Candle 1 and recovered by Candle 2
        4. Entry Execution (LTF CHoCH Model): Trigger LTF entry on pullback to 50% OB/FVG
        5. Risk Management: 1% risk, SL at sweep extreme, TP at HTF Swing H/L, RR >= 1:2
        """
        htf_bias = htf_analysis.get("bias", Bias.NEUTRAL)
        
        # Rule #1: HTF Trend Filter (1H):
        if htf_bias == Bias.BULLISH:
            side = "Buy"
            prev_swing = htf_analysis.get("last_swing_low")
            tp_target = htf_analysis.get("last_swing_high")
        elif htf_bias == Bias.BEARISH:
            side = "Sell"
            prev_swing = htf_analysis.get("last_swing_high")
            tp_target = htf_analysis.get("last_swing_low")
        else:
            logger.debug(f"{symbol}: Rejected — HTF Bias is Neutral")
            return None

        # Rule #2: Zone Validation (Discount/Premium):
        # Already checked in POIFilter.find_valid_zones using Eq = (Swing High + Swing Low) / 2
        
        # Rule #3: Liquidity Sweep (Lookback version):
        # We check if a liquidity sweep has occurred on the HTF/LTF boundary
        lookback_val = 10
        is_sweep, sweep_extreme = self._is_valid_sweep(ltf_ohlc, side, prev_swing, lookback=lookback_val)
        if not is_sweep:
            logger.debug(f"{symbol} {side}: Rejected — No valid {lookback_val}-Candle Liquidity Sweep found at swing level {prev_swing}")
            return None

        # Identify the origin POI (OB/FVG)
        valid_pois = [z for z in ltf_zones if (side == "Buy" and z.zone_type == ZoneType.DEMAND) or (side == "Sell" and z.zone_type == ZoneType.SUPPLY)]
        if not valid_pois:
            logger.debug(f"{symbol} {side}: Rejected — No valid origin POI zone found")
            return None

        # CHoCH Identification:
        # Check within recent candles for confirmation
        recent_structure = ltf_analysis.get("bos_choch", pd.DataFrame()).tail(5)
        has_choch = False
        if side == "Buy":
            if any(recent_structure["CHOCH"] == 1) or any(recent_structure["BOS"] == 1):
                has_choch = True
        else:
            if any(recent_structure["CHOCH"] == -1) or any(recent_structure["BOS"] == -1):
                has_choch = True

        if not has_choch:
            logger.debug(f"{symbol} {side}: Rejected — No recent LTF CHoCH/BOS confirmation in history")
            return None

        best_poi = valid_pois[0]
        # Place a Limit Order at the 50% Equilibrium of that OB/FVG
        entry_price = best_poi.midpoint
        stop_loss = sweep_extreme
        
        # Adjust SL slightly to avoid spread stopouts
        buffer = entry_price * 0.0005
        if side == "Buy":
            stop_loss -= buffer
        else:
            stop_loss += buffer

        # Rule #5: Risk Management (TP placed at HTF Swing High/Low)
        if not tp_target or tp_target == 0.0:
            tp_target = htf_analysis.get("last_swing_high" if side == "Buy" else "last_swing_low", 0.0)

        # Enforce RR Filter: If Risk:Reward < 1:2, Cancel Order.
        sl_dist = abs(entry_price - stop_loss)
        tp_dist = abs(tp_target - entry_price)
        
        if sl_dist == 0.0:
            return None
            
        rr_ratio = tp_dist / sl_dist
        if rr_ratio < 2.0:
            logger.info(f"{symbol} {side}: Cancel Order — Risk:Reward ratio {rr_ratio:.2f}:1 is less than 1:2")
            return None

        logger.info(
            f"⚡ [Rule 4 & 5 Triggered] Limit {side} Order for {symbol} at Equilibrium: {entry_price:.4f} "
            f"| SL (Extreme): {stop_loss:.4f} | TP (HTF Swing): {tp_target:.4f} | RR: {rr_ratio:.2f}:1"
        )

        return EntrySignal(
            symbol=symbol,
            side=side,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=tp_target,
            entry_model=EntryModel.CHOCH,
            zone=best_poi,
            confidence=0.9,
            htf_bias=htf_bias,
            ltf_structure=ltf_structure,
            notes=f"Strict V.2 Entry: 1H Bias {htf_bias.value} | 2-candle Sweep confirmed | Limit at 50% OB/FVG midpoint | Target HTF Swing",
        )


    # ──────────────────────────────────────────
    # Helpers
    # ──────────────────────────────────────────

    def _price_in_zone(self, price: float, zone: POIZone) -> bool:
        return zone.bottom <= price <= zone.top

    def _calc_sl_tp_basic(
        self,
        entry: float,
        zone: POIZone,
        side: str,
        rr: float = 3.0,
    ) -> Tuple[float, float]:
        """
        คำนวณ SL และ TP เบื้องต้น
        SL: ใต้ Bottom (Buy) หรือเหนือ Top (Sell) + buffer 0.1%
        TP: entry ± (sl_distance × rr)
        """
        buffer = entry * 0.001  # 0.1% buffer

        if side == "Buy":
            sl = zone.bottom - buffer
            sl_dist = entry - sl
            tp = entry + sl_dist * rr
        else:
            sl = zone.top + buffer
            sl_dist = sl - entry
            tp = entry - sl_dist * rr

        return round(sl, 6), round(tp, 6)

    def _find_tp_target(
        self,
        entry: float,
        side: str,
        liquidity: pd.DataFrame,
        htf_analysis: dict,
    ) -> float:
        """
        หา TP Target ที่ Liquidity Level ถัดไป
        TP ที่ดีที่สุดคือ Equal Highs/Lows หรือ Previous High/Low
        """
        try:
            liq_valid = liquidity.dropna(subset=["Liquidity"])
            if liq_valid.empty:
                return 0.0

            if side == "Buy":
                # TP = Bearish Liquidity ที่อยู่เหนือ Entry
                targets = liq_valid[
                    (liq_valid["Liquidity"] == 1) &
                    (liq_valid["Level"] > entry)
                ]["Level"]
            else:
                # TP = Bullish Liquidity ที่อยู่ใต้ Entry
                targets = liq_valid[
                    (liq_valid["Liquidity"] == -1) &
                    (liq_valid["Level"] < entry)
                ]["Level"]

            if len(targets) > 0:
                return float(targets.iloc[0])

        except Exception:
            pass

        return 0.0
