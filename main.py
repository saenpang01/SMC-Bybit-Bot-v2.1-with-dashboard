"""
SMC Bybit Trading System — Main Entry Point

Usage:
  python main.py dashboard     — เปิด Web Dashboard
  python main.py bot           — รัน Auto Trading Bot
  python main.py backtest      — รัน Backtest
  python main.py scan          — สแกน Signal ครั้งเดียว (ไม่ Loop)
"""

import sys

# Reconfigure standard output streams to UTF-8 to prevent UnicodeEncodeError on Windows
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
if hasattr(sys.stderr, 'reconfigure'):
    try:
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass

import yaml
import logging
import argparse
from pathlib import Path

# ── Setup logging ──
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/bot.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("main")


def load_config(path: str = "config.yaml") -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def run_dashboard():
    """เปิด Web Dashboard"""
    import uvicorn
    import sys
    sys.path.insert(0, str(Path(__file__).parent))

    config = load_config()
    dash_cfg = config.get("dashboard", {})
    port = dash_cfg.get("port", 8080)
    host = dash_cfg.get("host", "0.0.0.0")

    logger.info(f"🌐 Starting Dashboard at http://localhost:{port}")
    logger.info("   กด Ctrl+C เพื่อหยุด")

    uvicorn.run(
        "dashboard.app:app",
        host=host,
        port=port,
        reload=False,
        log_level="warning",
    )


def run_bot(skip_confirm: bool = False):
    """รัน Auto Trading Bot"""
    import sys
    sys.path.insert(0, str(Path(__file__).parent))

    logger.info("🤖 Starting Auto Trading Bot...")
    logger.warning("⚠️  นี่คือการเทรดด้วยเงินจริง! ตรวจสอบ config.yaml ก่อน")
    logger.warning("   กด Ctrl+C เพื่อหยุด Bot")

    if not skip_confirm:
        response = input("\nยืนยันการเริ่ม Bot? (พิมพ์ 'yes' เพื่อยืนยัน): ")
        if response.strip().lower() != 'yes':
            logger.info("❌ Bot ถูกยกเลิก")
            return
    else:
        logger.info("✅ Confirmation skipped by --yes flag")

    from bot.trader import AutoTrader
    bot = AutoTrader(config_path="config.yaml")
    bot.run()


def run_backtest(symbol: str = "BTCUSDT", days: int = 180, csv_path: str = None, htf_csv: str = None, ltf_csv: str = None):
    """รัน Backtest"""
    import sys
    sys.path.insert(0, str(Path(__file__).parent))

    logger.info(f"📊 Starting Backtest: {symbol} | {days} days")

    config = load_config()
    bybit_cfg = config["bybit"]
    strat_cfg = config.get("strategy", {})

    from core.bybit_client import BybitClient
    from core.data_fetcher import DataFetcher
    from backtest.backtester import Backtester

    client = BybitClient(
        api_key=bybit_cfg["api_key"],
        api_secret=bybit_cfg["api_secret"],
        testnet=True,  # Backtest ใช้ Testnet
    )
    fetcher = DataFetcher(client)

    # Fetch historical data
    tf_cfg = config.get("timeframes", {})
    htf = tf_cfg.get("htf", "240")
    ltf = tf_cfg.get("ltf", "60")

    logger.info(f"Fetching {days} days of {htf} data for {symbol}...")
    htf_ohlc = fetcher.get_historical(symbol, htf, days_back=days, csv_path=htf_csv or csv_path)

    logger.info(f"Fetching {days} days of {ltf} data for {symbol}...")
    ltf_ohlc = fetcher.get_historical(symbol, ltf, days_back=days, csv_path=ltf_csv or csv_path)

    if htf_ohlc is None or ltf_ohlc is None:
        logger.error("Failed to fetch historical data!")
        return

    # Run backtest
    backtester = Backtester(
        initial_balance=10000.0,
        risk_per_trade=config["risk"]["risk_per_trade"],
        min_rr=config["risk"]["min_rr_ratio"],
        swing_length=strat_cfg.get("swing_length", 10),
        min_score=strat_cfg.get("poi_min_score", 3),
    )

    result = backtester.run(
        htf_ohlc=htf_ohlc,
        ltf_ohlc=ltf_ohlc,
        symbol=symbol,
        htf_tf=f"{htf}m" if htf.isdigit() else htf,
        ltf_tf=f"{ltf}m" if ltf.isdigit() else ltf,
    )

    # Print detailed results
    print("\n" + "="*60)
    print(f"  BACKTEST RESULTS: {result.symbol}")
    print("="*60)
    print(f"  Period:          {result.period}")
    print(f"  Total Trades:    {result.total_trades}")
    print(f"  Wins:            {result.wins} ({result.win_rate:.1f}%)")
    print(f"  Losses:          {result.losses}")
    print(f"  Total PnL:       ${result.total_pnl:.2f} ({result.total_pnl_pct:.1f}%)")
    print(f"  Profit Factor:   {result.profit_factor:.2f}")
    print(f"  Max Drawdown:    {result.max_drawdown_pct:.1f}%")
    print(f"  Sharpe Ratio:    {result.sharpe_ratio:.2f}")
    print(f"  Final Balance:   ${result.final_balance:.2f}")
    print("="*60)

    # Save report
    from backtest.report_generator import generate_html_report
    report_path = f"logs/backtest_{symbol}_{days}d.html"
    generate_html_report(result, report_path)
    logger.info(f"📄 Report saved: {report_path}")


def run_scan():
    """สแกน Signal ครั้งเดียวทุก Symbol"""
    import sys
    sys.path.insert(0, str(Path(__file__).parent))

    config = load_config()
    bybit_cfg = config["bybit"]
    risk_cfg = config["risk"]

    from core.bybit_client import BybitClient
    from core.data_fetcher import DataFetcher
    from core.risk_manager import RiskManager
    from strategy.signal_engine import SignalEngine

    client = BybitClient(
        api_key=bybit_cfg["api_key"],
        api_secret=bybit_cfg["api_secret"],
        testnet=bybit_cfg.get("testnet", False),
    )
    fetcher = DataFetcher(client)
    rm = RiskManager(
        risk_per_trade=risk_cfg["risk_per_trade"],
        max_risk_per_day=risk_cfg["max_risk_per_day"],
        min_rr_ratio=risk_cfg["min_rr_ratio"],
    )
    engine = SignalEngine(data_fetcher=fetcher, risk_manager=rm, config=config)

    balance = client.get_balance("USDT")
    logger.info(f"💰 Balance: ${balance:.2f} USDT")

    symbols = config.get("symbols", ["BTCUSDT"])
    leverage_map = config.get("leverage", {})

    plans = engine.scan_all_symbols(
        symbols=symbols,
        balance=balance,
        leverage_map=leverage_map,
    )

    if plans:
        print(f"\n✅ Found {len(plans)} Signal(s):\n")
        for plan in plans:
            ts = plan.trade_setup
            print(f"  {ts.symbol} {ts.side} | Entry:{ts.entry_price:.4f} "
                  f"SL:{ts.stop_loss:.4f} TP:{ts.take_profit:.4f} | "
                  f"RR:{ts.rr_ratio:.1f} | Model:{ts.entry_model}")
    else:
        print("\n❌ No signals found at this time")


def main():
    parser = argparse.ArgumentParser(
        description="SMC Bybit Trading System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Commands:
  dashboard   เปิด Web Dashboard (http://localhost:8080)
  bot         รัน Auto Trading Bot
  backtest    รัน Backtest กับข้อมูลย้อนหลัง
  scan        สแกน Signal ทุก Symbol (ครั้งเดียว)
        """
    )
    parser.add_argument("command", choices=["dashboard", "bot", "backtest", "scan"],
                       nargs="?", default="dashboard")
    parser.add_argument("--symbol", default="BTCUSDT", help="Symbol for backtest")
    parser.add_argument("--days", type=int, default=180, help="Days of backtest data")
    parser.add_argument("--csv_path", help="Path to local CSV for backtest")
    parser.add_argument("--htf_csv", help="Path to local HTF CSV for backtest")
    parser.add_argument("--ltf_csv", help="Path to local LTF CSV for backtest")
    parser.add_argument("--yes", action="store_true", help="Skip confirmation prompt for bot")

    args = parser.parse_args()

    # Load config to set log level
    config = load_config()
    log_cfg = config.get("logging", {})
    log_level = log_cfg.get("level", "INFO").upper()
    logging.getLogger().setLevel(getattr(logging, log_level))

    print("""
  ╔══════════════════════════════════════════╗
  ║   SMC BYBIT TRADING SYSTEM v1.0          ║
  ║   Smart Money Concepts + Bybit API        ║
  ╚══════════════════════════════════════════╝
    """)

    if args.command == "dashboard":
        run_dashboard()
    elif args.command == "bot":
        run_bot(skip_confirm=args.yes)
    elif args.command == "backtest":
        run_backtest(
            symbol=args.symbol,
            days=args.days,
            csv_path=args.csv_path,
            htf_csv=args.htf_csv,
            ltf_csv=args.ltf_csv
        )
    elif args.command == "scan":
        run_scan()


if __name__ == "__main__":
    main()
