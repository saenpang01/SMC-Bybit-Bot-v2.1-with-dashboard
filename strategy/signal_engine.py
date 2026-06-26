"""
Strategy: Signal Engine
รวม Multi-Timeframe Analysis ทั้งหมดเป็น Trade Signal สมบูรณ์

Flow:
1. ดึงข้อมูล HTF (4H/1D) → วิเคราะห์ Bias + Major POI
2. ดึงข้อมูล LTF (1H/15m) → หา Entry POI + Entry Model
3. Validate ด้วย Risk Manager
4. ส่ง EntrySignal กลับ
"""

import logging
from typing import Optional, List, Dict
from dataclasses import dataclass

import pandas as pd

from core.data_fetcher import DataFetcher
from core.risk_manager import RiskManager, TradeSetup
from strategy.market_structure import MarketStructureAnalyzer, Bias
from strategy.poi_filter import POIFilter, POIZone
from strategy.entry_models import EntryModelEngine, EntrySignal

logger = logging.getLogger(__name__)


@dataclass
class TradePlan:
    """แผนการเทรดที่สมบูรณ์ พร้อม Execute"""
    signal: EntrySignal
    trade_setup: TradeSetup
    htf_bias: str
    ltf_confirmation: str
    symbol: str


class SignalEngine:
    """
    Multi-Timeframe SMC Signal Engine
    HTF (4H/1D) → Bias + Major POI
    LTF (1H/15m) → Entry Trigger + Confirmation
    """

    def __init__(
        self,
        data_fetcher: DataFetcher,
        risk_manager: RiskManager,
        config: dict,
    ):
        self.data_fetcher = data_fetcher
        self.risk_manager = risk_manager
        self.config = config

        # Components
        self.ms_analyzer = MarketStructureAnalyzer(
            swing_length=config.get("strategy", {}).get("swing_length", 10),
            close_break=True,
        )
        self.poi_filter = POIFilter(
            swing_length=config.get("strategy", {}).get("swing_length", 10),
            min_ob_strength=config.get("strategy", {}).get("poi_min_ob_strength", 50.0),
            min_score=config.get("strategy", {}).get("poi_min_score", 2),
        )
        self.entry_engine = EntryModelEngine(
            enabled_models=config.get("entry_models", {})
        )

        # Timeframe config
        tf_config = config.get("timeframes", {})
        self.htf = tf_config.get("htf", "60")      # Primary HTF (Bias)
        self.ltf = tf_config.get("ltf", "15")      # Entry LTF (POI + Trigger)

    def scan_symbol(
        self,
        symbol: str,
        balance: float,
        leverage: int = 10,
        open_positions: int = 0,
    ) -> Optional[TradePlan]:
        """
        สแกน 1 Symbol และคืน TradePlan ถ้าพบสัญญาณ
        
        Args:
            symbol: เช่น "BTCUSDT"
            balance: USDT Balance ปัจจุบัน
            leverage: Leverage ที่ใช้
            open_positions: จำนวน position ที่เปิดอยู่
        
        Returns:
            TradePlan ถ้าพบ signal ที่ valid, None ถ้าไม่พบ
        """
        logger.info(f"🔍 Scanning {symbol}...")

        # ── Step 0: Check if we can trade ──
        can_trade, reason = self.risk_manager.can_open_trade(open_positions)
        if not can_trade:
            logger.info(f"⛔ {symbol}: Cannot open trade — {reason}")
            return None

        # ── Step 1: Fetch HTF Data (1H) ──
        data_config = self.config.get("data", {})
        htf_limit = data_config.get("htf_limit", 200)
        ltf_limit = data_config.get("ltf_limit", 500)

        htf_ohlc = self.data_fetcher.get_ohlcv(symbol, self.htf, limit=htf_limit)

        if htf_ohlc is None or htf_ohlc.empty:
            logger.warning(f"{symbol}: No HTF data available")
            return None

        # ── Step 2: HTF Market Structure Analysis ──
        htf_analysis = self.ms_analyzer.analyze(htf_ohlc)
        htf_bias = htf_analysis["bias"]

        
        # ─ Rule #1: Major Structure Filter ─
        # Reject counter-trend signals based on HTF Bias.
        # This will be enforced during Entry Model evaluation later.

        logger.info(f"{symbol}: HTF Bias = {htf_bias.value}")

        # ── Step 3: HTF POI Zones ──
        htf_swing_hl = htf_analysis["swing_hl"]
        htf_bos_choch = htf_analysis["bos_choch"]

        htf_zones = self.poi_filter.find_valid_zones(
            ohlc=htf_ohlc,
            swing_hl=htf_swing_hl,
            bos_choch=htf_bos_choch,
            swing_high=htf_analysis["last_swing_high"],
            swing_low=htf_analysis["last_swing_low"],
            bias_direction=1 if htf_bias == Bias.BULLISH else -1,
        )

        if not htf_zones:
            logger.debug(f"{symbol}: No valid HTF zones")
            return None

        # ── Step 4: Fetch LTF Data ──
        ltf_ohlc = self.data_fetcher.get_ohlcv(symbol, self.ltf, limit=ltf_limit)

        if ltf_ohlc is None or ltf_ohlc.empty:
            logger.warning(f"{symbol}: No LTF data available")
            return None

        # ── Step 5: LTF Market Structure ──
        ltf_analysis = self.ms_analyzer.analyze(ltf_ohlc)

        # ── Step 6: LTF POI Zones (Entry Zones) ──
        ltf_swing_hl = ltf_analysis["swing_hl"]
        ltf_bos_choch = ltf_analysis["bos_choch"]

        ltf_zones = self.poi_filter.find_valid_zones(
            ohlc=ltf_ohlc,
            swing_hl=ltf_swing_hl,
            bos_choch=ltf_bos_choch,
            swing_high=ltf_analysis["last_swing_high"],
            swing_low=ltf_analysis["last_swing_low"],
            bias_direction=1 if htf_bias == Bias.BULLISH else -1,
        )

        # ── Step 7: Get Liquidity Levels for TP ──
        liquidity = self.poi_filter.get_liquidity_levels(ltf_ohlc, ltf_swing_hl)

        # ── Step 8: Find Entry Signal ──
        signal = self.entry_engine.evaluate(
            symbol=symbol,
            ltf_ohlc=ltf_ohlc,
            htf_analysis=htf_analysis,
            ltf_analysis=ltf_analysis,
            ltf_zones=ltf_zones if ltf_zones else htf_zones,
            liquidity_levels=liquidity,
        )

        if signal is None:
            logger.debug(f"{symbol}: No entry signal")
            return None

        # ── Step 9: Validate with Risk Manager ──
        lev = self.config.get("leverage", {}).get(symbol, leverage)
        min_qty = self.data_fetcher.client.get_min_qty(symbol)
        qty_prec = self.data_fetcher.client.get_qty_precision(symbol)

        # Need TP for RR calculation
        if signal.take_profit == 0.0:
            # Fallback TP: 3× SL distance
            sl_dist = abs(signal.entry_price - signal.stop_loss)
            signal.take_profit = (
                signal.entry_price + sl_dist * 3
                if signal.side == "Buy"
                else signal.entry_price - sl_dist * 3
            )

        trade_setup = self.risk_manager.calculate_position_size(
            balance=balance,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            symbol=symbol,
            leverage=lev,
            min_qty=min_qty,
            qty_precision=qty_prec,
        )

        if trade_setup is None:
            logger.info(f"{symbol}: Signal rejected by Risk Manager")
            return None

        # Enrich trade_setup with signal metadata
        trade_setup.entry_model = signal.entry_model.value
        trade_setup.timeframe = f"HTF:{self.htf} LTF:{self.ltf}"
        trade_setup.reasoning = signal.notes

        return TradePlan(
            signal=signal,
            trade_setup=trade_setup,
            htf_bias=htf_bias.value,
            ltf_confirmation=ltf_analysis["last_structure"],
            symbol=symbol,
        )

    def scan_all_symbols(
        self,
        symbols: List[str],
        balance: float,
        leverage_map: Dict[str, int] = None,
        open_positions: int = 0,
    ) -> List[TradePlan]:
        """
        สแกนทุก Symbol และคืน List ของ TradePlans
        
        Returns:
            List ของ TradePlan เรียงตาม confidence สูงสุด
        """
        if leverage_map is None:
            leverage_map = {}

        plans = []
        for symbol in symbols:
            lev = leverage_map.get(symbol, 10)
            plan = self.scan_symbol(
                symbol=symbol,
                balance=balance,
                leverage=lev,
                open_positions=open_positions + len(plans),
            )
            if plan:
                plans.append(plan)

        # Sort by confidence
        plans.sort(key=lambda p: p.signal.confidence, reverse=True)

        if plans:
            logger.info(f"✅ Found {len(plans)} trade plan(s) from {len(symbols)} symbols")
        else:
            logger.info(f"No trade plans found from {len(symbols)} symbols")

        return plans
