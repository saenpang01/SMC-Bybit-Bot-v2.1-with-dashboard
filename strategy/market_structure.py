"""
Strategy: Market Structure Analyzer
วิเคราะห์โครงสร้างตลาดตาม SMC:
- Swing High / Low
- Break of Structure (BOS)
- Change of Character (CHoCH)
- Market Bias (Bullish / Bearish)
- Strong / Weak Highs & Lows
"""

import sys
import logging
import numpy as np
import pandas as pd
from typing import Optional, Tuple
from pathlib import Path
from enum import Enum

# Add SMC library to path
smc_path = Path(__file__).parent.parent.parent / "smart-money-concepts-master"
if str(smc_path) not in sys.path:
    sys.path.insert(0, str(smc_path))

from smartmoneyconcepts import smc

logger = logging.getLogger(__name__)


class Bias(Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"


class MarketStructureAnalyzer:
    """
    วิเคราะห์ Market Structure ตาม SMC หลักการ
    ใช้ smartmoneyconcepts library เป็น engine หลัก
    """

    def __init__(self, swing_length: int = 10, close_break: bool = True):
        """
        Args:
            swing_length: จำนวน candles ทั้งซ้าย-ขวาในการหา Swing H/L
            close_break: ใช้ Close price ในการ Break Structure (ตาม Logic.txt)
        """
        self.swing_length = swing_length
        self.close_break = close_break

    def analyze(self, ohlc: pd.DataFrame) -> dict:
        """
        วิเคราะห์ Market Structure ทั้งหมดในครั้งเดียว
        
        Args:
            ohlc: DataFrame [open, high, low, close, volume]
        
        Returns:
            dict ที่มีทุก indicator:
            {
                "swing_hl": DataFrame,
                "bos_choch": DataFrame,
                "bias": Bias,
                "last_swing_high": float,
                "last_swing_low": float,
                "strong_high": float,
                "strong_low": float,
                "last_structure": str,  # "BOS_bull", "BOS_bear", "CHoCH_bull", "CHoCH_bear"
            }
        """
        if ohlc is None or len(ohlc) < self.swing_length * 4:
            logger.warning("Insufficient data for market structure analysis")
            return self._empty_result()

        try:
            # ── Step 1: Swing Highs & Lows ──
            swing_hl = smc.swing_highs_lows(ohlc, swing_length=self.swing_length)
            swing_hl.index = ohlc.index

            # ── Step 2: BOS & CHoCH ──
            bos_choch = smc.bos_choch(ohlc, swing_hl, close_break=self.close_break)
            bos_choch.index = ohlc.index

            # ── Step 3: Determine Bias ──
            bias = self._determine_bias(bos_choch)

            # ── Step 4: Last Swing Points ──
            last_sh, last_sl = self._get_last_swing_points(ohlc, swing_hl)

            # ── Step 5: Strong/Weak Highs & Lows ──
            strong_high, strong_low = self._get_strong_weak_levels(ohlc, swing_hl, bos_choch)

            # ── Step 6: Last Structure Event ──
            last_structure = self._get_last_structure(bos_choch)

            return {
                "swing_hl": swing_hl,
                "bos_choch": bos_choch,
                "bias": bias,
                "last_swing_high": last_sh,
                "last_swing_low": last_sl,
                "strong_high": strong_high,
                "strong_low": strong_low,
                "last_structure": last_structure,
                "last_close": float(ohlc["close"].iloc[-1]),
            }

        except Exception as e:
            logger.error(f"Market structure analysis failed: {e}", exc_info=True)
            return self._empty_result()

    def get_swing_highs_lows(self, ohlc: pd.DataFrame) -> pd.DataFrame:
        """ดึงเฉพาะ Swing Highs & Lows"""
        df = smc.swing_highs_lows(ohlc, swing_length=self.swing_length)
        df.index = ohlc.index
        return df

    def get_bos_choch(
        self,
        ohlc: pd.DataFrame,
        swing_hl: Optional[pd.DataFrame] = None,
    ) -> pd.DataFrame:
        """ดึงเฉพาะ BOS & CHoCH"""
        if swing_hl is None:
            swing_hl = smc.swing_highs_lows(ohlc, swing_length=self.swing_length)
            swing_hl.index = ohlc.index
        df = smc.bos_choch(ohlc, swing_hl, close_break=self.close_break)
        df.index = ohlc.index
        return df

    def get_bias(self, ohlc: pd.DataFrame) -> Bias:
        """ดึงเฉพาะ Market Bias"""
        swing_hl = smc.swing_highs_lows(ohlc, swing_length=self.swing_length)
        swing_hl.index = ohlc.index
        bos_choch = smc.bos_choch(ohlc, swing_hl, close_break=self.close_break)
        bos_choch.index = ohlc.index
        return self._determine_bias(bos_choch)

    def is_valid_bos(self, ohlc: pd.DataFrame, direction: str = "bullish") -> bool:
        """
        ตรวจสอบว่ามี BOS ที่ถูกต้องเกิดขึ้นล่าสุด
        ตาม Logic.txt: ต้องปิดด้วยเนื้อเทียน (close_break=True)
        
        Args:
            direction: "bullish" หรือ "bearish"
        """
        try:
            swing_hl = smc.swing_highs_lows(ohlc, swing_length=self.swing_length)
            swing_hl.index = ohlc.index
            bos_choch = smc.bos_choch(ohlc, swing_hl, close_break=self.close_break)
            bos_choch.index = ohlc.index

            # Check recent candles for BOS
            recent = bos_choch.tail(10)
            bos_col = recent["BOS"].dropna()

            if direction == "bullish":
                return any(bos_col == 1)
            else:
                return any(bos_col == -1)
        except Exception:
            return False

    def is_valid_choch(self, ohlc: pd.DataFrame, direction: str = "bullish") -> bool:
        """
        ตรวจสอบว่ามี CHoCH ที่ถูกต้องเกิดขึ้นล่าสุด
        CHoCH = สัญญาณที่ดีที่สุดของการกลับตัว
        """
        try:
            swing_hl = smc.swing_highs_lows(ohlc, swing_length=self.swing_length)
            swing_hl.index = ohlc.index
            bos_choch = smc.bos_choch(ohlc, swing_hl, close_break=self.close_break)
            bos_choch.index = ohlc.index

            recent = bos_choch.tail(5)
            choch_col = recent["CHOCH"].dropna()

            if direction == "bullish":
                return any(choch_col == 1)
            else:
                return any(choch_col == -1)
        except Exception:
            return False

    # ──────────────────────────────────────────
    # Private Methods
    # ──────────────────────────────────────────

    def _determine_bias(self, bos_choch: pd.DataFrame) -> Bias:
        """
        กำหนด Market Bias จาก BOS/CHoCH ล่าสุด
        
        Logic v2.1:
        - ต้องมีการยืนยันด้วย Body Close (ซึ่ง smc library ทำให้อยู่แล้วถ้า close_break=True)
        - เน้นการไหลตามเทรนด์หลัก (HTF)
        """
        try:
            # Get only the absolute latest structural break
            bos_valid = bos_choch["BOS"].dropna()
            choch_valid = bos_choch["CHOCH"].dropna()

            last_bos_idx = bos_valid.index[-1] if not bos_valid.empty else None
            last_choch_idx = choch_valid.index[-1] if not choch_valid.empty else None

            if last_bos_idx is None and last_choch_idx is None:
                return Bias.NEUTRAL

            # Determine which came last
            if last_choch_idx is None or (last_bos_idx is not None and last_bos_idx > last_choch_idx):
                direction = int(bos_valid.iloc[-1])
            else:
                direction = int(choch_valid.iloc[-1])

            return Bias.BULLISH if direction == 1 else Bias.BEARISH

        except Exception as e:
            logger.error(f"Bias determination error: {e}")
            return Bias.NEUTRAL

    def _get_last_swing_points(
        self,
        ohlc: pd.DataFrame,
        swing_hl: pd.DataFrame,
    ) -> Tuple[float, float]:
        """ดึง Swing High/Low ล่าสุด"""
        try:
            highs = swing_hl[swing_hl["HighLow"] == 1]["Level"]
            lows = swing_hl[swing_hl["HighLow"] == -1]["Level"]

            last_sh = float(highs.iloc[-1]) if len(highs) > 0 else float(ohlc["high"].max())
            last_sl = float(lows.iloc[-1]) if len(lows) > 0 else float(ohlc["low"].min())

            return last_sh, last_sl
        except Exception:
            return float(ohlc["high"].max()), float(ohlc["low"].min())

    def _get_strong_weak_levels(
        self,
        ohlc: pd.DataFrame,
        swing_hl: pd.DataFrame,
        bos_choch: pd.DataFrame,
    ) -> Tuple[float, float]:
        """
        ระบุ Strong High/Low ตาม Logic.txt:
        - Strong Low = Low ที่ทำให้ราคาขึ้นไปทำ New High ได้
        - Strong High = High ที่ทำให้ราคาลงไปทำ New Low ได้
        """
        try:
            highs = swing_hl[swing_hl["HighLow"] == 1]
            lows = swing_hl[swing_hl["HighLow"] == -1]

            # Get BOS levels for reference
            bullish_bos = bos_choch[bos_choch["BOS"] == 1]["Level"].dropna()
            bearish_bos = bos_choch[bos_choch["BOS"] == -1]["Level"].dropna()

            # Most recent swing points as default
            strong_high = float(highs["Level"].iloc[-1]) if len(highs) > 0 else float(ohlc["high"].max())
            strong_low = float(lows["Level"].iloc[-1]) if len(lows) > 0 else float(ohlc["low"].min())

            return strong_high, strong_low

        except Exception:
            return float(ohlc["high"].max()), float(ohlc["low"].min())

    def _get_last_structure(self, bos_choch: pd.DataFrame) -> str:
        """ดึง Market Structure event ล่าสุด"""
        try:
            bos_last = bos_choch["BOS"].dropna()
            choch_last = bos_choch["CHOCH"].dropna()

            last_bos_idx = bos_last.index[-1] if len(bos_last) > 0 else None
            last_choch_idx = choch_last.index[-1] if len(choch_last) > 0 else None

            if last_bos_idx is None and last_choch_idx is None:
                return "None"

            if last_choch_idx is None or (last_bos_idx is not None and last_bos_idx > last_choch_idx):
                val = int(bos_last.iloc[-1])
                return "BOS_bull" if val == 1 else "BOS_bear"
            else:
                val = int(choch_last.iloc[-1])
                return "CHoCH_bull" if val == 1 else "CHoCH_bear"

        except Exception:
            return "None"

    def _empty_result(self) -> dict:
        return {
            "swing_hl": pd.DataFrame(),
            "bos_choch": pd.DataFrame(),
            "bias": Bias.NEUTRAL,
            "last_swing_high": 0.0,
            "last_swing_low": 0.0,
            "strong_high": 0.0,
            "strong_low": 0.0,
            "last_structure": "None",
            "last_close": 0.0,
        }
