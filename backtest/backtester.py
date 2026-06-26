"""
Backtest Engine
ทดสอบกลยุทธ์ SMC กับข้อมูลย้อนหลังจาก Bybit
รองรับ Multi-pair, Multi-Timeframe
"""

import logging
import pandas as pd
import numpy as np
from typing import List, Optional, Dict
from dataclasses import dataclass, field
from datetime import datetime

from strategy.market_structure import MarketStructureAnalyzer, Bias
from strategy.poi_filter import POIFilter, ZoneType
from strategy.entry_models import EntryModelEngine, EntrySignal, EntryModel

logger = logging.getLogger(__name__)


@dataclass
class BacktestTrade:
    """บันทึก Trade หนึ่งรายการใน Backtest"""
    entry_idx: int
    exit_idx: int
    symbol: str
    side: str
    entry_price: float
    exit_price: float
    stop_loss: float
    take_profit: float
    qty: float
    pnl: float
    pnl_pct: float
    rr_actual: float
    is_win: bool
    entry_model: str
    htf_bias: str
    duration_candles: int
    exit_reason: str   # "TP", "SL", "EOD"


@dataclass
class BacktestResult:
    """ผลการ Backtest ทั้งหมด"""
    symbol: str
    timeframe: str
    period: str
    total_trades: int = 0
    wins: int = 0
    losses: int = 0
    win_rate: float = 0.0
    total_pnl: float = 0.0
    total_pnl_pct: float = 0.0
    avg_rr: float = 0.0
    max_drawdown: float = 0.0
    max_drawdown_pct: float = 0.0
    profit_factor: float = 0.0
    sharpe_ratio: float = 0.0
    initial_balance: float = 10000.0
    final_balance: float = 0.0
    trades: List[BacktestTrade] = field(default_factory=list)
    equity_curve: List[float] = field(default_factory=list)


class Backtester:
    """
    SMC Strategy Backtester
    จำลองการเทรดตาม Signal Engine บนข้อมูลย้อนหลัง
    """

    def __init__(
        self,
        initial_balance: float = 10000.0,
        risk_per_trade: float = 0.01,
        min_rr: float = 2.0,
        swing_length: int = 10,
        min_score: int = 3,
        commission_pct: float = 0.0006,  # 0.06% Bybit maker fee
    ):
        self.initial_balance = initial_balance
        self.risk_per_trade = risk_per_trade
        self.min_rr = min_rr
        self.swing_length = swing_length
        self.min_score = min_score
        self.commission_pct = commission_pct

        self.ms_analyzer = MarketStructureAnalyzer(swing_length=swing_length)
        self.poi_filter = POIFilter(swing_length=swing_length, min_score=min_score)
        self.entry_engine = EntryModelEngine()

    def run(
        self,
        htf_ohlc: pd.DataFrame,
        ltf_ohlc: pd.DataFrame,
        symbol: str = "BTCUSDT",
        htf_tf: str = "4H",
        ltf_tf: str = "1H",
    ) -> BacktestResult:
        """
        รัน Backtest
        
        Args:
            htf_ohlc: HTF DataFrame (4H/1D)
            ltf_ohlc: LTF DataFrame (1H/15m)
            symbol: Symbol name
            htf_tf: HTF label
            ltf_tf: LTF label
        
        Returns:
            BacktestResult
        """
        result = BacktestResult(
            symbol=symbol,
            timeframe=f"{htf_tf}/{ltf_tf}",
            period=f"{ltf_ohlc.index[0].date()} to {ltf_ohlc.index[-1].date()}",
            initial_balance=self.initial_balance,
        )

        balance = self.initial_balance
        equity_curve = [balance]
        trades = []

        logger.info(
            f"Starting Backtest: {symbol} | "
            f"{result.period} | {len(ltf_ohlc)} candles"
        )

        # We need a minimum lookback for analysis
        lookback = max(self.swing_length * 4 + 10, 100)

        # Walk-forward simulation
        for i in range(lookback, len(ltf_ohlc) - 1):
            # Simulate "current" view: only data up to index i
            ltf_window = ltf_ohlc.iloc[:i+1]
            current_close = float(ltf_window["close"].iloc[-1])
            current_high = float(ltf_window["high"].iloc[-1])
            current_low = float(ltf_window["low"].iloc[-1])

            # Get corresponding HTF window
            ltf_timestamp = ltf_window.index[-1]
            htf_window = htf_ohlc[htf_ohlc.index <= ltf_timestamp]
            if len(htf_window) < lookback // 3:
                continue

            # ── Analyze HTF ──
            try:
                htf_analysis = self.ms_analyzer.analyze(htf_window)
                htf_bias = htf_analysis["bias"]

                if htf_bias == Bias.NEUTRAL:
                    continue

                # ── Analyze LTF ──
                ltf_analysis = self.ms_analyzer.analyze(ltf_window)

                htf_zones = self.poi_filter.find_valid_zones(
                    ohlc=htf_window,
                    swing_hl=htf_analysis["swing_hl"],
                    bos_choch=htf_analysis["bos_choch"],
                    swing_high=htf_analysis["last_swing_high"],
                    swing_low=htf_analysis["last_swing_low"],
                    bias_direction=1 if htf_bias == Bias.BULLISH else -1,
                )

                ltf_zones = self.poi_filter.find_valid_zones(
                    ohlc=ltf_window,
                    swing_hl=ltf_analysis["swing_hl"],
                    bos_choch=ltf_analysis["bos_choch"],
                    swing_high=ltf_analysis["last_swing_high"],
                    swing_low=ltf_analysis["last_swing_low"],
                    bias_direction=1 if htf_bias == Bias.BULLISH else -1,
                )

                use_zones = ltf_zones if ltf_zones else htf_zones
                if not use_zones:
                    continue

                # ── Get Signal ──
                signal = self.entry_engine.evaluate(
                    symbol=symbol,
                    ltf_ohlc=ltf_window,
                    htf_analysis=htf_analysis,
                    ltf_analysis=ltf_analysis,
                    ltf_zones=use_zones,
                )

                if signal is None:
                    continue

                # Validate RR
                sl_dist = abs(signal.entry_price - signal.stop_loss)
                tp_dist = abs(signal.take_profit - signal.entry_price)
                if sl_dist <= 0 or tp_dist / sl_dist < self.min_rr:
                    continue

                # ── Calculate position size ──
                risk_amount = balance * self.risk_per_trade
                qty = risk_amount / sl_dist

                # ── Simulate trade outcome ──
                trade = self._simulate_trade(
                    signal=signal,
                    qty=qty,
                    entry_idx=i,
                    ltf_ohlc=ltf_ohlc,
                    htf_bias=htf_bias.value,
                )

                if trade is None:
                    continue

                # ── Apply commission ──
                commission = trade.entry_price * qty * self.commission_pct * 2
                trade.pnl -= commission

                # ── Update balance ──
                balance += trade.pnl
                trade.pnl_pct = trade.pnl / self.initial_balance * 100

                trades.append(trade)
                equity_curve.append(balance)

                # Skip forward to trade exit (avoid overlapping trades)
                i = trade.exit_idx

            except Exception as e:
                logger.debug(f"Backtest error at index {i}: {e}")
                continue

        # ── Calculate Results ──
        result.trades = trades
        result.equity_curve = equity_curve
        result.final_balance = balance
        result.total_trades = len(trades)

        if trades:
            wins = [t for t in trades if t.is_win]
            losses = [t for t in trades if not t.is_win]
            result.wins = len(wins)
            result.losses = len(losses)
            result.win_rate = len(wins) / len(trades) * 100
            result.total_pnl = sum(t.pnl for t in trades)
            result.total_pnl_pct = (balance - self.initial_balance) / self.initial_balance * 100
            result.avg_rr = np.mean([t.rr_actual for t in trades]) if trades else 0

            # Profit Factor
            gross_profit = sum(t.pnl for t in wins) if wins else 0
            gross_loss = abs(sum(t.pnl for t in losses)) if losses else 1
            result.profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0

            # Max Drawdown
            equity_arr = np.array(equity_curve)
            rolling_max = np.maximum.accumulate(equity_arr)
            drawdowns = (equity_arr - rolling_max) / rolling_max
            result.max_drawdown_pct = float(abs(drawdowns.min()) * 100)
            result.max_drawdown = float(abs((equity_arr - rolling_max).min()))

            # Sharpe Ratio (annualized, assuming daily returns)
            pnls = [t.pnl for t in trades]
            if len(pnls) > 1:
                mean_pnl = np.mean(pnls)
                std_pnl = np.std(pnls)
                result.sharpe_ratio = (mean_pnl / std_pnl * np.sqrt(252)) if std_pnl > 0 else 0

        self._log_results(result)
        return result

    def _simulate_trade(
        self,
        signal: EntrySignal,
        qty: float,
        entry_idx: int,
        ltf_ohlc: pd.DataFrame,
        htf_bias: str,
    ) -> Optional[BacktestTrade]:
        """จำลองผล Trade โดยเพิ่ม Spread Buffer เข้าไปด้วย (v2.1)"""
        entry = signal.entry_price
        sl = signal.stop_loss
        tp = signal.take_profit
        side = signal.side

        # ── Step 1: Realistic Price Buffers (Spread/Slippage) ──
        # หักระยะ SL ออกไปอีก 0.05% และร่นระยะ TP เข้ามา 0.05%
        buffer_pct = 0.0005 
        
        if side == "Buy":
            real_sl = sl * (1 - buffer_pct)
            real_tp = tp * (1 - buffer_pct)
        else:
            real_sl = sl * (1 + buffer_pct)
            real_tp = tp * (1 + buffer_pct)

        sl_dist = abs(entry - real_sl)
        if sl_dist <= 0:
            return None

        # Look at future candles
        max_candles = 100 # Increased for v2.1 (higher TF)
        future = ltf_ohlc.iloc[entry_idx + 1: entry_idx + 1 + max_candles]

        for j, (idx, row) in enumerate(future.iterrows()):
            h = float(row["high"])
            lo = float(row["low"])

            if side == "Buy":
                if lo <= real_sl:
                    return BacktestTrade(
                        entry_idx=entry_idx, exit_idx=entry_idx + j + 1,
                        symbol=signal.symbol, side=side,
                        entry_price=entry, exit_price=real_sl,
                        stop_loss=real_sl, take_profit=tp, qty=qty,
                        pnl=-sl_dist * qty, pnl_pct=0, rr_actual=0,
                        is_win=False, entry_model=signal.entry_model.value,
                        htf_bias=htf_bias,
                        duration_candles=j + 1, exit_reason="SL",
                    )
                if h >= real_tp and tp > 0:
                    tp_dist = abs(tp - entry)
                    return BacktestTrade(
                        entry_idx=entry_idx, exit_idx=entry_idx + j + 1,
                        symbol=signal.symbol, side=side,
                        entry_price=entry, exit_price=real_tp,
                        stop_loss=real_sl, take_profit=tp, qty=qty,
                        pnl=tp_dist * qty, pnl_pct=0, rr_actual=tp_dist / sl_dist,
                        is_win=True, entry_model=signal.entry_model.value,
                        htf_bias=htf_bias,
                        duration_candles=j + 1, exit_reason="TP",
                    )
            else: # Sell
                if h >= real_sl:
                    return BacktestTrade(
                        entry_idx=entry_idx, exit_idx=entry_idx + j + 1,
                        symbol=signal.symbol, side=side,
                        entry_price=entry, exit_price=real_sl,
                        stop_loss=real_sl, take_profit=tp, qty=qty,
                        pnl=-sl_dist * qty, pnl_pct=0, rr_actual=0,
                        is_win=False, entry_model=signal.entry_model.value,
                        htf_bias=htf_bias,
                        duration_candles=j + 1, exit_reason="SL",
                    )
                if lo <= real_tp and tp > 0:
                    tp_dist = abs(entry - tp)
                    return BacktestTrade(
                        entry_idx=entry_idx, exit_idx=entry_idx + j + 1,
                        symbol=signal.symbol, side=side,
                        entry_price=entry, exit_price=real_tp,
                        stop_loss=real_sl, take_profit=tp, qty=qty,
                        pnl=tp_dist * qty, pnl_pct=0, rr_actual=tp_dist / sl_dist,
                        is_win=True, entry_model=signal.entry_model.value,
                        htf_bias=htf_bias,
                        duration_candles=j + 1, exit_reason="TP",
                    )

        # Time exit (no SL/TP hit)
        last_close = float(future["close"].iloc[-1]) if len(future) > 0 else entry
        if side == "Buy":
            pnl = (last_close - entry) * qty
        else:
            pnl = (entry - last_close) * qty

        return BacktestTrade(
            entry_idx=entry_idx, exit_idx=entry_idx + len(future),
            symbol=signal.symbol, side=side,
            entry_price=entry, exit_price=last_close,
            stop_loss=sl, take_profit=tp, qty=qty,
            pnl=pnl, pnl_pct=0,
            rr_actual=abs(pnl) / (sl_dist * qty) if sl_dist > 0 else 0,
            is_win=pnl > 0, entry_model=signal.entry_model.value,
            htf_bias=htf_bias,
            duration_candles=len(future), exit_reason="EOD",
        )

    def _log_results(self, result: BacktestResult):
        """แสดงผลสรุปใน Log"""
        logger.info("=" * 60)
        logger.info(f"BACKTEST RESULTS: {result.symbol} | {result.period}")
        logger.info("=" * 60)
        logger.info(f"Total Trades:    {result.total_trades}")
        logger.info(f"Win Rate:        {result.win_rate:.1f}%")
        logger.info(f"Total PnL:       ${result.total_pnl:.2f} ({result.total_pnl_pct:.1f}%)")
        logger.info(f"Profit Factor:   {result.profit_factor:.2f}")
        logger.info(f"Max Drawdown:    {result.max_drawdown_pct:.1f}%")
        logger.info(f"Sharpe Ratio:    {result.sharpe_ratio:.2f}")
        logger.info(f"Final Balance:   ${result.final_balance:.2f}")
        logger.info("=" * 60)
