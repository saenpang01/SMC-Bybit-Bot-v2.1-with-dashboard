"""
Auto Trader Bot
เปิด/ปิด Order อัตโนมัติผ่าน Bybit API
Monitor Position และจัดการ SL/TP
"""

import time
import logging
import yaml
from typing import Optional, Dict, List
from datetime import datetime, timedelta

from core.bybit_client import BybitClient
from core.data_fetcher import DataFetcher
from core.risk_manager import RiskManager
from strategy.signal_engine import SignalEngine, TradePlan
from bot.order_manager import OrderManager
from bot.telegram_notify import TelegramNotifier

logger = logging.getLogger(__name__)


class AutoTrader:
    """
    Automated SMC Trading Bot
    รันแบบ Loop — สแกน → Signal → Execute → Monitor
    """

    def __init__(self, config_path: str = "config.yaml"):
        # Load config
        with open(config_path, "r", encoding="utf-8") as f:
            self.config = yaml.safe_load(f)

        bybit_cfg = self.config["bybit"]
        risk_cfg = self.config["risk"]
        tele_cfg = self.config.get("telegram", {})

        # Initialize components
        self.client = BybitClient(
            api_key=bybit_cfg["api_key"],
            api_secret=bybit_cfg["api_secret"],
            testnet=bybit_cfg.get("testnet", False),
        )
        self.data_fetcher = DataFetcher(self.client)
        self.risk_manager = RiskManager(
            risk_per_trade=risk_cfg["risk_per_trade"],
            max_risk_per_day=risk_cfg["max_risk_per_day"],
            min_rr_ratio=risk_cfg["min_rr_ratio"],
            max_concurrent=risk_cfg["max_concurrent"],
        )
        self.signal_engine = SignalEngine(
            data_fetcher=self.data_fetcher,
            risk_manager=self.risk_manager,
            config=self.config,
        )
        self.order_manager = OrderManager(self.client)
        self.notifier = None
        if tele_cfg.get("enabled"):
            self.notifier = TelegramNotifier(tele_cfg["bot_token"], tele_cfg["chat_id"])

        self.symbols = self.config["symbols"]
        self.leverage_map = self.config.get("leverage", {})
        self.scan_interval = 60  # seconds between scans

        # Active trades tracking
        self.active_plans: Dict[str, TradePlan] = {}

        # Setup initial leverage for all symbols
        self._setup_leverage()

        logger.info(
            f"🤖 AutoTrader initialized | "
            f"Symbols: {self.symbols} | "
            f"Testnet: {bybit_cfg.get('testnet', False)}"
        )

    def run(self):
        """เริ่ม Trading Loop (blocking)"""
        logger.info("🚀 Starting Auto Trading Bot...")

        while True:
            try:
                self._trading_cycle()
            except KeyboardInterrupt:
                logger.info("⛔ Bot stopped by user")
                break
            except Exception as e:
                logger.error(f"Trading cycle error: {e}", exc_info=True)

            logger.debug(f"Sleeping {self.scan_interval}s before next scan...")
            time.sleep(self.scan_interval)

    def _trading_cycle(self):
        """วงจรการเทรดหนึ่งรอบ"""
        now = datetime.now().strftime("%H:%M:%S")
        logger.info(f"─── Scan Cycle [{now}] ───")

        # ── Step 1: Update balance ──
        balance = self.client.get_balance("USDT")
        if balance <= 0:
            logger.error("Balance is 0! Cannot trade.")
            return

        self.risk_manager.initial_balance = balance
        logger.info(f"💰 Balance: ${balance:.2f} USDT")

        # ── Step 2: Check existing positions ──
        open_positions = self.client.get_positions()
        logger.info(f"📊 Open Positions: {len(open_positions)}")

        # Monitor and manage existing positions
        for pos in open_positions:
            self.order_manager.manage_position(pos)

        # ── Step 3: Scan for new signals ──
        can_trade, reason = self.risk_manager.can_open_trade(len(open_positions))
        if not can_trade:
            logger.info(f"⛔ Skipping scan: {reason}")
            return

        plans = self.signal_engine.scan_all_symbols(
            symbols=self.symbols,
            balance=balance,
            leverage_map=self.leverage_map,
            open_positions=len(open_positions),
        )

        # ── Step 4: Execute best plan ──
        for plan in plans:
            if plan.symbol not in [p["symbol"] for p in open_positions]:
                self._execute_plan(plan)
                break  # Execute one at a time per cycle

    def _execute_plan(self, plan: TradePlan):
        """ส่ง Order ไปยัง Bybit"""
        ts = plan.trade_setup
        sig = plan.signal

        logger.info(
            f"\n{'='*50}\n"
            f"🔔 EXECUTING TRADE\n"
            f"Symbol: {ts.symbol} | Side: {ts.side}\n"
            f"Entry: {ts.entry_price:.4f} | SL: {ts.stop_loss:.4f} | TP: {ts.take_profit:.4f}\n"
            f"Qty: {ts.qty} | Risk: ${ts.risk_amount:.2f} | RR: {ts.rr_ratio:.1f}:1\n"
            f"Model: {ts.entry_model} | HTF Bias: {plan.htf_bias}\n"
            f"{'='*50}"
        )

        # Place order with SL/TP
        order = self.client.place_order(
            symbol=ts.symbol,
            side=ts.side,
            qty=ts.qty,
            order_type="Limit",
            price=ts.entry_price,
            sl=ts.stop_loss,
            tp=ts.take_profit,
            comment=f"{ts.entry_model[:8]}_{plan.htf_bias[:4]}",
        )

        if order:
            self.active_plans[ts.symbol] = plan
            if self.notifier:
                self.notifier.notify_signal({
                    "symbol": ts.symbol,
                    "side": ts.side,
                    "entry_price": ts.entry_price,
                    "stop_loss": ts.stop_loss,
                    "take_profit": ts.take_profit,
                    "rr_ratio": ts.rr_ratio,
                    "entry_model": ts.entry_model,
                    "timeframe": ts.timeframe
                })
            logger.info(f"✅ Order placed: {ts.symbol} | ID: {order.get('orderId')}")
        else:
            logger.error(f"❌ Failed to place order: {ts.symbol}")

    def _setup_leverage(self):
        """ตั้ง Leverage ทุก Symbol ก่อนเริ่ม"""
        for symbol in self.symbols:
            lev = self.leverage_map.get(symbol, 10)
            success = self.client.set_leverage(symbol, lev)
            if success:
                logger.info(f"  ✅ {symbol}: Leverage set to {lev}x")
            else:
                logger.warning(f"  ⚠️ {symbol}: Failed to set leverage")
