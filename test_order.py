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
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from core.bybit_client import BybitClient

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("test_order")

def run_test():
    # Load config
    with open("config.yaml", "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    
    bybit_cfg = config["bybit"]
    client = BybitClient(
        api_key=bybit_cfg["api_key"],
        api_secret=bybit_cfg["api_secret"],
        testnet=bybit_cfg.get("testnet", False),
    )
    
    symbol = "SOLUSDT"
    side = "Buy"
    
    # Get instrument info to check min qty
    info = client.get_instrument_info(symbol)
    min_qty = float(info["lotSizeFilter"]["minOrderQty"]) if info else 0.1
    logger.info(f"Min Qty for {symbol}: {min_qty}")
    
    # Use a small qty (e.g., 0.1 SOL is about $15-20 depending on price, but let's check min)
    qty = min_qty
    
    logger.info(f"Placing Market {side} order for {qty} {symbol}...")
    order = client.place_order(
        symbol=symbol,
        side=side,
        qty=qty,
        order_type="Market",
        comment="TEST_ORDER"
    )
    
    if order:
        logger.info(f"✅ Order Placed Successfully! Order ID: {order.get('orderId')}")
        
        # Optional: Close it immediately to minimize risk
        time_to_sleep = 2
        logger.info(f"Waiting {time_to_sleep}s then closing position...")
        import time
        time.sleep(time_to_sleep)
        
        logger.info("Closing position...")
        close_order = client.close_position(symbol, side, qty)
        if close_order:
            logger.info(f"✅ Position Closed Successfully! Order ID: {close_order.get('orderId')}")
        else:
            logger.error("❌ Failed to close position manually.")
    else:
        logger.error("❌ Failed to place order. Check your API keys and balance.")

if __name__ == "__main__":
    run_test()
