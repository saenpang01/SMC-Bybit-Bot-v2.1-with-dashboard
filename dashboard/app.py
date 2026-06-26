"""
Dashboard: FastAPI Server
Serve Web Dashboard พร้อม REST API + WebSocket
"""

import json
import logging
import yaml
import asyncio
from typing import Optional
from pathlib import Path
from datetime import datetime

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse

# Setup
BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="SMC Trading Dashboard", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

logger = logging.getLogger(__name__)

# Lazy-load trading components
_config = None
_client = None
_data_fetcher = None
_signal_engine = None
_risk_manager = None

def get_config():
    global _config
    if _config is None:
        config_path = Path(__file__).parent.parent / "config.yaml"
        with open(config_path, "r", encoding="utf-8") as f:
            _config = yaml.safe_load(f)
    return _config

def get_trading_components():
    global _client, _data_fetcher, _signal_engine, _risk_manager
    if _client is None:
        import sys
        sys.path.insert(0, str(Path(__file__).parent.parent))
        from core.bybit_client import BybitClient
        from core.data_fetcher import DataFetcher
        from core.risk_manager import RiskManager
        from strategy.signal_engine import SignalEngine

        config = get_config()
        bybit_cfg = config["bybit"]
        risk_cfg = config["risk"]

        _client = BybitClient(
            api_key=bybit_cfg["api_key"],
            api_secret=bybit_cfg["api_secret"],
            testnet=bybit_cfg.get("testnet", False),
        )
        _data_fetcher = DataFetcher(_client)
        _risk_manager = RiskManager(
            risk_per_trade=risk_cfg["risk_per_trade"],
            max_risk_per_day=risk_cfg["max_risk_per_day"],
            min_rr_ratio=risk_cfg["min_rr_ratio"],
        )
        _signal_engine = SignalEngine(
            data_fetcher=_data_fetcher,
            risk_manager=_risk_manager,
            config=config,
        )

    return _client, _data_fetcher, _signal_engine, _risk_manager


# ── WebSocket connection manager ──
class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, data: dict):
        msg = json.dumps(data)
        for ws in self.active.copy():
            try:
                await ws.send_text(msg)
            except Exception:
                self.disconnect(ws)


manager = ConnectionManager()


# ── Routes ──

@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = STATIC_DIR / "index.html"
    return html_path.read_text(encoding="utf-8")


@app.get("/api/config")
async def get_config_api():
    config = get_config()
    return {
        "symbols": config.get("symbols", []),
        "timeframes": config.get("timeframes", {}),
        "risk": config.get("risk", {}),
    }


@app.get("/api/klines/{symbol}")
async def get_klines(symbol: str, interval: str = "60", limit: int = 300):
    try:
        client, data_fetcher, _, _ = get_trading_components()
        df = data_fetcher.get_ohlcv(symbol, interval, limit=limit, use_cache=True)
        if df is None or df.empty:
            raise HTTPException(status_code=404, detail="No data")

        klines = []
        for ts, row in df.iterrows():
            klines.append({
                "time": int(ts.timestamp()),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
            })
        return {"symbol": symbol, "interval": interval, "data": klines}

    except Exception as e:
        logger.error(f"get_klines error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/smc/{symbol}")
async def get_smc_indicators(symbol: str, interval: str = "60", limit: int = 300):
    """คืน SMC Indicators: OB, FVG, BOS/CHoCH, Swing H/L"""
    try:
        import sys
        import math
        sys.path.insert(0, str(Path(__file__).parent.parent))

        client, data_fetcher, _, _ = get_trading_components()
        from strategy.market_structure import MarketStructureAnalyzer
        from strategy.poi_filter import POIFilter

        df = data_fetcher.get_ohlcv(symbol, interval, limit=limit)
        if df is None or df.empty:
            return {
                "symbol": symbol, "bias": "neutral", "last_structure": "None",
                "swing_high": 0, "swing_low": 0, "swings": [], "structures": [], "zones": []
            }

        ms = MarketStructureAnalyzer(swing_length=10)
        analysis = ms.analyze(df)
        poi = POIFilter(swing_length=10, min_score=2)

        swing_hl = analysis["swing_hl"]
        bos_choch = analysis["bos_choch"]

        # Safe helper to convert any index value to Unix timestamp
        def to_ts(idx_val):
            try:
                if hasattr(idx_val, 'timestamp'):
                    return int(idx_val.timestamp())
                val = int(idx_val)
                # If value looks like ms (>1e10), convert to seconds
                return val // 1000 if val > 1e10 else val
            except Exception:
                return 0

        def safe_float(v):
            try:
                f = float(v)
                return None if math.isnan(f) else f
            except Exception:
                return None

        # Format swing highs/lows — use notna() filter, robust against index mismatch
        swings = []
        if swing_hl is not None and not swing_hl.empty and "HighLow" in swing_hl.columns:
            try:
                valid_swings = swing_hl[swing_hl["HighLow"].notna()]
                for i, row in valid_swings.iterrows():
                    hl_val = safe_float(row.get("HighLow"))
                    lv_val = safe_float(row.get("Level"))
                    if hl_val is not None and lv_val is not None:
                        swings.append({
                            "time": to_ts(i),
                            "type": "high" if hl_val == 1 else "low",
                            "level": lv_val,
                        })
            except Exception as swing_err:
                logger.warning(f"swing_hl parsing error: {swing_err}")

        # Format BOS/CHoCH
        structures = []
        if bos_choch is not None and not bos_choch.empty:
            try:
                for i, row in bos_choch.iterrows():
                    ts = to_ts(i)
                    level_val = safe_float(row.get("Level"))
                    bos_val = safe_float(row.get("BOS"))
                    choch_val = safe_float(row.get("CHOCH"))

                    if bos_val and bos_val != 0:
                        structures.append({
                            "time": ts,
                            "type": "BOS",
                            "direction": "bull" if bos_val > 0 else "bear",
                            "level": level_val or 0,
                        })
                    if choch_val and choch_val != 0:
                        structures.append({
                            "time": ts,
                            "type": "CHoCH",
                            "direction": "bull" if choch_val > 0 else "bear",
                            "level": level_val or 0,
                        })
            except Exception as bos_err:
                logger.warning(f"bos_choch parsing error: {bos_err}")

        # Format Order Block zones
        ob_zones = []
        try:
            zones = poi.find_valid_zones(
                ohlc=df,
                swing_hl=swing_hl,
                bos_choch=bos_choch,
                swing_high=analysis["last_swing_high"],
                swing_low=analysis["last_swing_low"],
            )
            for zone in zones:
                ob_zones.append({
                    "type": zone.zone_type.value,
                    "top": zone.top,
                    "bottom": zone.bottom,
                    "score": zone.score,
                    "strength": zone.strength_pct,
                })
        except Exception as zone_err:
            logger.warning(f"POI zone parsing error: {zone_err}")

        return {
            "symbol": symbol,
            "bias": analysis["bias"].value,
            "last_structure": analysis["last_structure"],
            "swing_high": analysis["last_swing_high"],
            "swing_low": analysis["last_swing_low"],
            "swings": swings,
            "structures": structures,
            "zones": ob_zones,
        }

    except Exception as e:
        logger.error(f"get_smc error: {e}", exc_info=True)
        # Return safe empty data so the chart still loads without crashing the browser
        return {
            "symbol": symbol, "bias": "neutral", "last_structure": "None",
            "swing_high": 0, "swing_low": 0, "swings": [], "structures": [], "zones": []
        }


@app.get("/api/balance")
async def get_balance():
    try:
        client, _, _, _ = get_trading_components()
        balance = client.get_balance("USDT")
        return {"usdt": balance}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/positions")
async def get_positions():
    try:
        client, _, _, _ = get_trading_components()
        positions = client.get_positions()
        result = []
        for p in positions:
            result.append({
                "symbol": p.get("symbol"),
                "side": p.get("side"),
                "size": float(p.get("size", 0)),
                "entry_price": float(p.get("avgPrice", 0)),
                "unrealised_pnl": float(p.get("unrealisedPnl", 0)),
                "sl": float(p.get("stopLoss", 0)),
                "tp": float(p.get("takeProfit", 0)),
                "leverage": p.get("leverage"),
            })
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/scan/{symbol}")
async def scan_signal(symbol: str):
    """Scan หา Signal สำหรับ Symbol หนึ่งตัว"""
    try:
        client, data_fetcher, signal_engine, risk_manager = get_trading_components()
        balance = client.get_balance("USDT")
        plan = signal_engine.scan_symbol(
            symbol=symbol,
            balance=balance,
            leverage=get_config().get("leverage", {}).get(symbol, 10),
        )

        if plan is None:
            return {"symbol": symbol, "signal": None, "message": "No signal found"}

        ts = plan.trade_setup
        sig = plan.signal
        return {
            "symbol": symbol,
            "signal": {
                "side": ts.side,
                "entry": ts.entry_price,
                "sl": ts.stop_loss,
                "tp": ts.take_profit,
                "qty": ts.qty,
                "risk_usdt": round(ts.risk_amount, 2),
                "reward_usdt": round(ts.reward_amount, 2),
                "rr": round(ts.rr_ratio, 2),
                "model": ts.entry_model,
                "htf_bias": plan.htf_bias,
                "confidence": round(sig.confidence, 2),
                "notes": sig.notes,
            }
        }
    except Exception as e:
        logger.error(f"scan error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.websocket("/ws/price")
async def websocket_price(websocket: WebSocket):
    """WebSocket สำหรับ Real-time price updates"""
    await manager.connect(websocket)
    try:
        config = get_config()
        symbols = config.get("symbols", ["BTCUSDT"])

        while True:
            try:
                client, data_fetcher, _, _ = get_trading_components()
                prices = {}
                for sym in symbols:
                    ticker = client.get_ticker(sym)
                    if ticker:
                        prices[sym] = {
                            "price": float(ticker.get("lastPrice", 0)),
                            "change24h": float(ticker.get("price24hPcnt", 0)) * 100,
                            "volume24h": float(ticker.get("volume24h", 0)),
                        }

                await manager.broadcast({
                    "type": "prices",
                    "data": prices,
                    "timestamp": datetime.now().isoformat(),
                })

            except Exception as e:
                logger.error(f"WS price error: {e}")

            await asyncio.sleep(5)

    except WebSocketDisconnect:
        manager.disconnect(websocket)


@app.websocket("/ws/logs")
async def websocket_logs(websocket: WebSocket):
    """WebSocket สำหรับ Real-time bot logs"""
    await manager.connect(websocket)
    try:
        log_path = Path(__file__).parent.parent / "logs" / "bot.log"
        if not log_path.exists():
            await websocket.send_text(json.dumps({"type": "log", "msg": "Log file not found"}))
            return

        # Send last 20 lines initially using a memory-efficient deque
        from collections import deque
        with open(log_path, "r", encoding="utf-8") as f:
            last_lines = deque(f, maxlen=20)
            for line in last_lines:
                await websocket.send_text(json.dumps({"type": "log", "msg": line.strip()}))

        # Watch for new lines
        with open(log_path, "r", encoding="utf-8") as f:
            f.seek(0, 2)  # Move to end
            while True:
                if websocket not in manager.active:
                    break
                    
                line = f.readline()
                if not line:
                    await asyncio.sleep(1)
                    continue
                try:
                    await websocket.send_text(json.dumps({"type": "log", "msg": line.strip()}))
                except Exception:
                    break

    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        logger.error(f"WS logs error: {e}")
        manager.disconnect(websocket)


if __name__ == "__main__":
    import uvicorn
    config = get_config()
    dash_cfg = config.get("dashboard", {})
    uvicorn.run(
        "dashboard.app:app",
        host=dash_cfg.get("host", "0.0.0.0"),
        port=dash_cfg.get("port", 8080),
        reload=False,
        log_level="info",
    )
