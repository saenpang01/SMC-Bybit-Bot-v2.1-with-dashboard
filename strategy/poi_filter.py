"""
Strategy: POI Filter
คัดกรอง Point of Interest (Demand/Supply Zone) ตาม 5 เงื่อนไข Logic.txt:
1. ต้องทำให้เกิด BOS หรือ CHoCH ก่อนหน้า
2. ต้องมี Imbalance (FVG) ออกจากโซน
3. ต้องเป็น Unmitigated Zone
4. ต้องอยู่ใน Discount (Buy) หรือ Premium (Sell)
5. OB Strength ต้องสูงพอ
"""

import sys
import logging
import numpy as np
import pandas as pd
from typing import List, Optional, Dict, Any
from dataclasses import dataclass, field
from pathlib import Path
from enum import Enum

smc_path = Path(__file__).parent.parent.parent / "smart-money-concepts-master"
if str(smc_path) not in sys.path:
    sys.path.insert(0, str(smc_path))

from smartmoneyconcepts import smc

logger = logging.getLogger(__name__)


class ZoneType(Enum):
    DEMAND = "demand"    # Bullish OB — ราคาน่าจะเด้งขึ้น
    SUPPLY = "supply"   # Bearish OB — ราคาน่าจะร่วงลง


@dataclass
class POIZone:
    """ข้อมูล POI Zone ที่ผ่าน Filter แล้ว"""
    zone_type: ZoneType
    top: float
    bottom: float
    midpoint: float
    strength_pct: float     # OB Strength (0-100)
    ob_index: int           # index ใน DataFrame
    caused_bos: bool        # ก่อให้เกิด BOS ไหม
    caused_choch: bool      # ก่อให้เกิด CHoCH ไหม
    has_fvg: bool           # มี FVG ออกจากโซนไหม
    is_unmitigated: bool    # ยังไม่ถูก Mitigate ไหม
    in_premium_discount: bool  # อยู่ใน Premium/Discount ไหม
    fib_50: float           # ค่า Fibonacci 50% (Equilibrium)
    score: int = 0          # คะแนนรวม (max 5)
    timeframe: str = ""     # Timeframe ที่พบ


class POIFilter:
    """
    คัดกรอง Demand/Supply Zones ด้วย 5 เงื่อนไข SMC
    ยิ่ง score สูง ยิ่งน่าเชื่อถือ
    """

    def __init__(
        self,
        swing_length: int = 10,
        min_ob_strength: float = 50.0,
        close_mitigation: bool = False,
        min_score: int = 3,  # ต้องผ่านอย่างน้อย 3 จาก 5 เงื่อนไข
    ):
        self.swing_length = swing_length
        self.min_ob_strength = min_ob_strength
        self.close_mitigation = close_mitigation
        self.min_score = min_score

    def find_valid_zones(
        self,
        ohlc: pd.DataFrame,
        swing_hl: pd.DataFrame,
        bos_choch: pd.DataFrame,
        swing_high: float = 0.0,
        swing_low: float = 0.0,
        bias_direction: int = 0,  # 1=bullish, -1=bearish, 0=any
    ) -> List[POIZone]:
        """
        หาและกรอง POI Zones ทั้งหมด
        
        Args:
            ohlc: OHLCV DataFrame
            swing_hl: จาก MarketStructureAnalyzer
            bos_choch: จาก MarketStructureAnalyzer
            swing_high: Swing High ล่าสุดสำหรับคำนวณ Fib
            swing_low: Swing Low ล่าสุดสำหรับคำนวณ Fib
            bias_direction: กรองตาม Bias
        
        Returns:
            List ของ POIZone ที่ผ่าน Filter เรียงจาก score สูงสุด
        """
        if ohlc is None or len(ohlc) < 20:
            return []

        try:
            # ── Get Order Blocks ──
            ob_data = smc.ob(ohlc, swing_hl, close_mitigation=self.close_mitigation)
            ob_data.index = ohlc.index

            # ── Get FVG ──
            fvg_data = smc.fvg(ohlc, join_consecutive=True)
            fvg_data.index = ohlc.index

            # ── Fibonacci 50% ──
            fib_50 = self._calc_fib_50(swing_high, swing_low)

            # ── Process each OB ──
            valid_zones: List[POIZone] = []

            for i, row in ob_data.iterrows():
                if pd.isna(row["OB"]):
                    continue

                ob_val = int(row["OB"])  # 1=bullish, -1=bearish

                # Filter by bias direction
                if bias_direction != 0 and ob_val != bias_direction:
                    continue

                zone_type = ZoneType.DEMAND if ob_val == 1 else ZoneType.SUPPLY

                top = float(row["Top"])
                bottom = float(row["Bottom"])
                midpoint = (top + bottom) / 2
                strength = float(row.get("Percentage", 0))
                mitigated_idx = row.get("MitigatedIndex", None)

                # ── Check 5 conditions ──
                # ─ Rule #2: Discount Zone Math Filter ─
                if swing_high > 0 and swing_low > 0:
                    equilibrium = (swing_high + swing_low) / 2
                    if zone_type == ZoneType.DEMAND and midpoint >= equilibrium:
                        continue # Invalid Zone for BUY (must be in Discount)
                    if zone_type == ZoneType.SUPPLY and midpoint <= equilibrium:
                        continue # Invalid Zone for SELL (must be in Premium)

                score = 0
                caused_bos, caused_choch = self._check_caused_structure(
                    i, bos_choch, ob_val
                )
                has_fvg = self._check_has_fvg(i, fvg_data, ob_val, ohlc)
                is_unmitigated = self._check_unmitigated(mitigated_idx)
                strong_enough = strength >= self.min_ob_strength

                # ─ Scoring ─
                if caused_bos or caused_choch:
                    score += 1
                if has_fvg:
                    score += 1
                if is_unmitigated:
                    score += 1
                if strong_enough:
                    score += 1

                # ─ Must be unmitigated at minimum ─
                if not is_unmitigated:
                    continue

                if score >= self.min_score:
                    # Fix: Use integer location safely
                    try:
                        idx_int = ohlc.index.get_loc(i)
                    except KeyError:
                        # Fallback if i is already an integer index
                        idx_int = int(i)
                        
                    zone = POIZone(
                        zone_type=zone_type,
                        top=top,
                        bottom=bottom,
                        midpoint=midpoint,
                        strength_pct=strength,
                        ob_index=idx_int,
                        caused_bos=caused_bos,
                        caused_choch=caused_choch,
                        has_fvg=has_fvg,
                        is_unmitigated=is_unmitigated,
                        in_premium_discount=True, # Always True due to filter
                        fib_50=fib_50,
                        score=score,
                    )
                    valid_zones.append(zone)

            # Sort by score (highest first), then by proximity to current price
            current_price = float(ohlc["close"].iloc[-1])
            valid_zones.sort(
                key=lambda z: (z.score, -abs(z.midpoint - current_price)),
                reverse=True,
            )

            logger.info(
                f"POI Filter: Found {len(valid_zones)} valid zones "
                f"(from {len(ob_data.dropna())} OBs)"
            )
            return valid_zones

        except Exception as e:
            logger.error(f"POI filter error: {e}", exc_info=True)
            return []

    def is_price_in_zone(self, price: float, zone: POIZone) -> bool:
        """ตรวจสอบว่าราคาปัจจุบันอยู่ใน Zone หรือไม่"""
        return zone.bottom <= price <= zone.top

    def get_nearest_zone(
        self,
        current_price: float,
        zones: List[POIZone],
        zone_type: Optional[ZoneType] = None,
    ) -> Optional[POIZone]:
        """หา POI Zone ที่ใกล้ราคาปัจจุบันมากที่สุด"""
        filtered = zones
        if zone_type:
            filtered = [z for z in zones if z.zone_type == zone_type]

        if not filtered:
            return None

        return min(filtered, key=lambda z: abs(z.midpoint - current_price))

    def get_fvg_zones(self, ohlc: pd.DataFrame, direction: int = 0) -> pd.DataFrame:
        """ดึง Fair Value Gaps"""
        try:
            fvg_data = smc.fvg(ohlc, join_consecutive=True)
            fvg_data.index = ohlc.index
            if direction != 0:
                fvg_data = fvg_data[fvg_data["FVG"] == direction]
            return fvg_data.dropna(subset=["FVG"])
        except Exception:
            return pd.DataFrame()

    def get_liquidity_levels(
        self,
        ohlc: pd.DataFrame,
        swing_hl: pd.DataFrame,
    ) -> pd.DataFrame:
        """ดึง Liquidity Levels (เป้าหมาย Take Profit)"""
        try:
            df = smc.liquidity(ohlc, swing_hl, range_percent=0.005)
            df.index = ohlc.index
            return df
        except Exception:
            return pd.DataFrame()

    # ──────────────────────────────────────────
    # Private condition checkers
    # ──────────────────────────────────────────

    def _check_caused_structure(
        self,
        ob_idx,
        bos_choch: pd.DataFrame,
        ob_direction: int,
    ) -> tuple[bool, bool]:
        """
        เงื่อนไข 1: โซนต้องก่อให้เกิด BOS หรือ CHoCH
        ดูว่ามี BOS/CHoCH หลัง OB index ไหม
        """
        caused_bos = False
        caused_choch = False
        try:
            # Look for BOS/CHoCH after the OB was created
            subsequent = bos_choch.loc[ob_idx:]
            if len(subsequent) > 1:
                subsequent = subsequent.iloc[1:]  # skip the OB candle itself

                bos_matches = subsequent["BOS"].dropna()
                choch_matches = subsequent["CHOCH"].dropna()

                caused_bos = any(bos_matches == ob_direction)
                caused_choch = any(choch_matches == ob_direction)

        except Exception:
            pass
        return caused_bos, caused_choch

    def _check_has_fvg(
        self,
        ob_idx,
        fvg_data: pd.DataFrame,
        ob_direction: int,
        ohlc: pd.DataFrame,
    ) -> bool:
        """
        เงื่อนไข 2: ต้องมี FVG (Imbalance) ออกจากโซน
        ดูว่ามี FVG ทิศทางเดียวกันในบริเวณใกล้ๆ OB ไหม
        """
        try:
            nearby = fvg_data.loc[ob_idx:]
            if len(nearby) > 0:
                nearby = nearby.iloc[:5]  # 5 candles หลัง OB
                matching = nearby["FVG"].dropna()
                return any(matching == ob_direction)
        except Exception:
            pass
        return False

    def _check_unmitigated(self, mitigated_idx) -> bool:
        """
        เงื่อนไข 3: ต้องเป็น Unmitigated Zone
        MitigatedIndex = 0 หรือ NaN = ยังไม่ถูก mitigate
        """
        if pd.isna(mitigated_idx):
            return True
        return float(mitigated_idx) == 0.0

    def _check_premium_discount(
        self,
        zone_midpoint: float,
        fib_50: float,
        zone_type: ZoneType,
        swing_high: float,
        swing_low: float,
    ) -> bool:
        """
        เงื่อนไข 4: Demand ต้องอยู่ใน Discount, Supply ต้องอยู่ใน Premium
        ตาม Logic.txt: ซื้อของถูก (Discount ≤ 50% Fib) ขายของแพง (Premium ≥ 50%)
        """
        if fib_50 == 0 or swing_high == swing_low:
            return True  # ไม่มีข้อมูล Fib — ไม่ filter

        if zone_type == ZoneType.DEMAND:
            return zone_midpoint <= fib_50  # Demand ใน Discount
        else:
            return zone_midpoint >= fib_50  # Supply ใน Premium

    def _calc_fib_50(self, swing_high: float, swing_low: float) -> float:
        """คำนวณ Fibonacci 50% Level"""
        if swing_high <= 0 or swing_low <= 0 or swing_high == swing_low:
            return 0.0
        return (swing_high + swing_low) / 2
