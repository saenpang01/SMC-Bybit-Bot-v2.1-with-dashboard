"""
Core: Risk Manager
คำนวณ Position Size และจัดการความเสี่ยงตาม Logic.txt
- Risk Per Trade: fixed % ของ Balance
- Position Sizing จาก SL distance
- RR Ratio validation
- Daily loss limit
"""

import logging
from typing import Optional, Tuple
from dataclasses import dataclass, field
from datetime import date

logger = logging.getLogger(__name__)


@dataclass
class TradeSetup:
    """ข้อมูลการเทรดก่อนส่ง Order"""
    symbol: str
    side: str               # "Buy" or "Sell"
    entry_price: float
    stop_loss: float
    take_profit: float
    qty: float              # คำนวณแล้ว
    risk_amount: float      # USDT ที่เสี่ยง
    reward_amount: float    # USDT ที่คาดหวัง
    rr_ratio: float
    entry_model: str        # ชื่อ Entry Model ที่ใช้
    timeframe: str
    reasoning: str = ""     # เหตุผลที่เข้าเทรด


@dataclass 
class DailyStats:
    """สถิติรายวัน"""
    date: date = field(default_factory=date.today)
    total_pnl: float = 0.0
    trades_taken: int = 0
    wins: int = 0
    losses: int = 0
    is_stopped: bool = False   # True = ถึง Daily Loss Limit


class RiskManager:
    """
    Mathematical Risk Manager
    ตาม Logic.txt: Risk per Trade คงที่, คำนวณ Lot Size จาก SL, Min RR Ratio
    """

    def __init__(
        self,
        risk_per_trade: float = 0.01,
        max_risk_per_day: float = 0.05,
        min_rr_ratio: float = 1.5,
        max_concurrent: int = 2,           # Reduced for v2.1
        commission_pct: float = 0.001,      # 0.1% Binance/Bybit standard
        min_sl_pct: float = 0.003,          # 0.3% Minimum SL distance
    ):
        self.risk_per_trade = risk_per_trade
        self.max_risk_per_day = max_risk_per_day
        self.min_rr_ratio = min_rr_ratio
        self.max_concurrent = max_concurrent
        self.commission_pct = commission_pct
        self.min_sl_pct = min_sl_pct

        self.daily_stats = DailyStats()
        self.initial_balance: float = 0.0

    def calculate_position_size(
        self,
        balance: float,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        symbol: str = "BTCUSDT",
        leverage: int = 10,
        min_qty: float = 0.001,
        qty_precision: int = 3,
    ) -> Optional[TradeSetup]:
        """
        คำนวณ Position Size โดยรวมค่าธรรมเนียมและกรองระยะ SL ขั้นต่ำ
        
        Logic v2.1:
        1. ตรวจสอบระยะ SL ขั้นต่ำ (min_sl_pct)
        2. คำนวณ Qty โดยรวมค่าธรรมเนียมเข้าเป็นส่วนหนึ่งของความเสี่ยง
           Qty = Risk Amount / (Distance + Fee per Unit)
        """
        if balance <= 0:
            logger.warning("Balance is 0 or negative")
            return None

        # Determine direction
        side = "Buy" if take_profit > entry_price else "Sell"

        # Calculate distances
        sl_dist = abs(entry_price - stop_loss)
        tp_dist = abs(take_profit - entry_price)

        # ── Step 1: Minimum SL Filter ──
        sl_pct = sl_dist / entry_price
        if sl_pct < self.min_sl_pct:
            logger.info(f"❌ {symbol}: SL distance too narrow ({sl_pct*100:.2f}% < {self.min_sl_pct*100:.2f}%)")
            return None

        # ── Step 2: Risk:Reward Check ──
        rr_ratio = tp_dist / sl_dist
        if rr_ratio < self.min_rr_ratio:
            logger.info(f"❌ {symbol}: RR {rr_ratio:.2f} below {self.min_rr_ratio}")
            return None

        # ── Step 3: Quantity Calculation (Including Fees) ──
        risk_amount = balance * self.risk_per_trade
        
        # Fee per coin (Entry + Exit)
        # Approximate exit price as entry for fee calculation to be conservative
        fee_per_unit = entry_price * self.commission_pct * 2
        
        # Qty = Risk / (SL_Distance + Fees)
        qty_raw = risk_amount / (sl_dist + fee_per_unit)
        qty = round(qty_raw, qty_precision)

        if qty < min_qty:
            qty = min_qty
            
        # Re-calculate actual risk with fees
        total_fees = qty * entry_price * self.commission_pct * 2
        actual_risk = (qty * sl_dist) + total_fees
        actual_reward = (qty * tp_dist) - total_fees
        net_rr = actual_reward / actual_risk if actual_risk > 0 else 0

        if net_rr < 1.0: # Net profit must at least cover the risk after fees
            logger.info(f"❌ {symbol}: Net RR {net_rr:.2f} too low after fees")
            return None

        trade_setup = TradeSetup(
            symbol=symbol,
            side=side,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            qty=qty,
            risk_amount=actual_risk,
            reward_amount=actual_reward,
            rr_ratio=net_rr,
            entry_model="",
            timeframe="",
        )

        logger.info(
            f"✅ Trade Setup (v2.1) | {symbol} {side} | "
            f"Qty:{qty} | Net RR:{net_rr:.2f} | Risk(incl. fee):${actual_risk:.2f}"
        )

        return trade_setup

    def can_open_trade(self, open_positions: int) -> Tuple[bool, str]:
        """
        ตรวจสอบว่าสามารถเปิด Trade ใหม่ได้ไหม
        
        Returns:
            (bool, reason_string)
        """
        # Check daily loss limit
        self._refresh_daily_stats()
        if self.daily_stats.is_stopped:
            return False, "Daily loss limit reached"

        # Check concurrent positions
        if open_positions >= self.max_concurrent:
            return False, f"Max concurrent positions ({self.max_concurrent}) reached"

        return True, "OK"

    def record_trade_result(self, pnl: float, is_win: bool):
        """บันทึกผลการเทรด"""
        self._refresh_daily_stats()

        self.daily_stats.total_pnl += pnl
        self.daily_stats.trades_taken += 1

        if is_win:
            self.daily_stats.wins += 1
        else:
            self.daily_stats.losses += 1

        # Check if daily loss limit hit
        if self.initial_balance > 0:
            loss_pct = abs(min(0, self.daily_stats.total_pnl)) / self.initial_balance
            if loss_pct >= self.max_risk_per_day:
                self.daily_stats.is_stopped = True
                logger.warning(
                    f"⛔ Daily loss limit {self.max_risk_per_day*100:.0f}% reached! "
                    f"Total PnL: {self.daily_stats.total_pnl:.2f} USDT"
                )

    def get_daily_summary(self) -> dict:
        """สรุปสถิติวันนี้"""
        total = self.daily_stats.trades_taken
        win_rate = (self.daily_stats.wins / total * 100) if total > 0 else 0

        return {
            "date": str(self.daily_stats.date),
            "trades": total,
            "wins": self.daily_stats.wins,
            "losses": self.daily_stats.losses,
            "win_rate": round(win_rate, 1),
            "total_pnl": round(self.daily_stats.total_pnl, 2),
            "is_stopped": self.daily_stats.is_stopped,
        }

    def calculate_fib_levels(
        self,
        swing_high: float,
        swing_low: float,
    ) -> dict:
        """
        คำนวณ Fibonacci Levels สำหรับ Premium/Discount Zones
        
        Returns:
            dict ของ Fib levels ที่สำคัญ
        """
        diff = swing_high - swing_low
        return {
            "0.0":   swing_low,
            "0.236": swing_low + diff * 0.236,
            "0.382": swing_low + diff * 0.382,
            "0.5":   swing_low + diff * 0.5,    # Equilibrium (50%)
            "0.618": swing_low + diff * 0.618,
            "0.705": swing_low + diff * 0.705,
            "0.786": swing_low + diff * 0.786,
            "1.0":   swing_high,
        }

    def is_in_discount(self, price: float, swing_high: float, swing_low: float) -> bool:
        """ตรวจสอบว่าราคาอยู่ใน Discount Zone (ต่ำกว่า 50% Fib) — ใช้สำหรับ BUY"""
        equilibrium = (swing_high + swing_low) / 2
        return price <= equilibrium

    def is_in_premium(self, price: float, swing_high: float, swing_low: float) -> bool:
        """ตรวจสอบว่าราคาอยู่ใน Premium Zone (สูงกว่า 50% Fib) — ใช้สำหรับ SELL"""
        equilibrium = (swing_high + swing_low) / 2
        return price >= equilibrium

    # ──────────────────────────────────────────
    # Internal
    # ──────────────────────────────────────────

    def _refresh_daily_stats(self):
        """รีเซ็ต Daily Stats ถ้าวันใหม่"""
        today = date.today()
        if self.daily_stats.date != today:
            logger.info(f"New day! Resetting daily stats. Previous: {self.daily_stats}")
            self.daily_stats = DailyStats(date=today)
