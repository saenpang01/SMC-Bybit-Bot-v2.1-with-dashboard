"""
Core: Bybit API Client
Wrapper สำหรับ Bybit REST API และ WebSocket
รองรับ Linear Perpetual (USDT-margined)
"""

import time
import logging
from typing import Optional, Dict, List, Any
from pybit.unified_trading import HTTP, WebSocket

logger = logging.getLogger(__name__)


class BybitClient:
    """
    Bybit Unified Trading API Client
    รองรับ REST API สำหรับดึงข้อมูลและส่ง Order
    """

    def __init__(self, api_key: str, api_secret: str, testnet: bool = False):
        self.api_key = api_key
        self.api_secret = api_secret
        self.testnet = testnet

        self.session = HTTP(
            testnet=testnet,
            api_key=api_key,
            api_secret=api_secret,
        )
        logger.info(f"BybitClient initialized | Testnet: {testnet}")

    # ──────────────────────────────────────────
    # Market Data
    # ──────────────────────────────────────────

    def get_klines(
        self,
        symbol: str,
        interval: str,
        limit: int = 200,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
    ) -> List[Dict]:
        """
        ดึง OHLCV Candlestick data จาก Bybit
        
        Args:
            symbol: เช่น "BTCUSDT"
            interval: "1", "5", "15", "60", "240", "D", "W"
            limit: จำนวน candles (max 1000)
            start_time: Unix timestamp ms (optional)
            end_time: Unix timestamp ms (optional)
        
        Returns:
            List of [timestamp, open, high, low, close, volume, turnover]
        """
        try:
            params = {
                "category": "linear",
                "symbol": symbol,
                "interval": interval,
                "limit": limit,
            }
            if start_time:
                params["start"] = start_time
            if end_time:
                params["end"] = end_time

            response = self.session.get_kline(**params)

            if response["retCode"] != 0:
                logger.error(f"Kline error: {response['retMsg']}")
                return []

            # Bybit returns newest first, reverse to oldest first
            klines = response["result"]["list"]
            klines.reverse()
            return klines

        except Exception as e:
            logger.error(f"get_klines failed [{symbol} {interval}]: {e}")
            return []

    def get_ticker(self, symbol: str) -> Optional[Dict]:
        """ดึงราคาปัจจุบัน"""
        try:
            response = self.session.get_tickers(
                category="linear",
                symbol=symbol
            )
            if response["retCode"] == 0:
                return response["result"]["list"][0]
            return None
        except Exception as e:
            logger.error(f"get_ticker failed [{symbol}]: {e}")
            return None

    def get_orderbook(self, symbol: str, limit: int = 25) -> Optional[Dict]:
        """ดึง Order Book"""
        try:
            response = self.session.get_orderbook(
                category="linear",
                symbol=symbol,
                limit=limit
            )
            if response["retCode"] == 0:
                return response["result"]
            return None
        except Exception as e:
            logger.error(f"get_orderbook failed [{symbol}]: {e}")
            return None

    # ──────────────────────────────────────────
    # Account & Position
    # ──────────────────────────────────────────

    def get_balance(self, coin: str = "USDT") -> float:
        """ดึง Wallet Balance"""
        try:
            response = self.session.get_wallet_balance(
                accountType="UNIFIED",
                coin=coin
            )
            # เพิ่มการ Debug response
            # logger.debug(f"Balance response: {response}")
            
            if response["retCode"] == 0:
                # ตรวจสอบโครงสร้างว่าอยู่ใน list หรือ dict
                # ลองดูว่า response['result'] มี 'list' ไหม
                result_list = response.get("result", {}).get("list", [])
                if result_list:
                    coins = result_list[0].get("coin", [])
                    for c in coins:
                        if c["coin"] == coin:
                            # ลองใช้ 'walletBalance' หรือ 'availableToWithdraw'
                            return float(c.get("walletBalance", 0))
            return 0.0
        except Exception as e:
            logger.error(f"get_balance failed: {e}")
            return 0.0

    def get_positions(self, symbol: Optional[str] = None) -> List[Dict]:
        """ดึง Open Positions"""
        try:
            params = {"category": "linear"}
            if symbol:
                params["symbol"] = symbol
            else:
                params["settleCoin"] = "USDT"

            response = self.session.get_positions(**params)
            if response["retCode"] == 0:
                # Return only non-zero positions
                return [
                    p for p in response["result"]["list"]
                    if float(p.get("size", 0)) > 0
                ]
            return []
        except Exception as e:
            logger.error(f"get_positions failed: {e}")
            return []

    def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict]:
        """ดึง Open Orders"""
        try:
            params = {"category": "linear"}
            if symbol:
                params["symbol"] = symbol
            else:
                params["settleCoin"] = "USDT"

            response = self.session.get_open_orders(**params)
            if response["retCode"] == 0:
                return response["result"]["list"]
            return []
        except Exception as e:
            logger.error(f"get_open_orders failed: {e}")
            return []

    # ──────────────────────────────────────────
    # Order Management
    # ──────────────────────────────────────────

    def set_leverage(self, symbol: str, leverage: int) -> bool:
        """ตั้ง Leverage สำหรับ Symbol"""
        try:
            response = self.session.set_leverage(
                category="linear",
                symbol=symbol,
                buyLeverage=str(leverage),
                sellLeverage=str(leverage),
            )
            if response["retCode"] == 0 or response["retCode"] == 110043:
                # 110043 = leverage not modified (same value)
                logger.info(f"Leverage set: {symbol} × {leverage}")
                return True
            logger.error(f"set_leverage failed: {response['retMsg']}")
            return False
        except Exception as e:
            logger.error(f"set_leverage failed [{symbol}]: {e}")
            return False

    def place_order(
        self,
        symbol: str,
        side: str,           # "Buy" or "Sell"
        qty: float,          # ปริมาณ (ใน Contract units)
        order_type: str = "Market",
        price: Optional[float] = None,
        sl: Optional[float] = None,
        tp: Optional[float] = None,
        reduce_only: bool = False,
        position_idx: Optional[int] = None,
        comment: str = "",
    ) -> Optional[Dict]:
        """
        เปิด Order
        
        Args:
            symbol: เช่น "BTCUSDT"
            side: "Buy" (Long) หรือ "Sell" (Short)
            qty: จำนวน contract
            order_type: "Market" หรือ "Limit"
            price: ราคาสำหรับ Limit Order
            sl: Stop Loss price
            tp: Take Profit price
            reduce_only: True = ปิด Position เท่านั้น
            position_idx: 0=One-way, 1=Hedge Buy, 2=Hedge Sell
        """
        try:
            # Auto-detect positionIdx if not provided
            if position_idx is None:
                # Hedge Mode logic for Linear Perpetual:
                # Open Long: side=Buy, idx=1
                # Close Long: side=Sell, idx=1, reduceOnly=True
                # Open Short: side=Sell, idx=2
                # Close Short: side=Buy, idx=2, reduceOnly=True
                if not reduce_only:
                    position_idx = 1 if side == "Buy" else 2
                else:
                    position_idx = 1 if side == "Sell" else 2

            params = {
                "category": "linear",
                "symbol": symbol,
                "side": side,
                "orderType": order_type,
                "qty": str(round(qty, 3)),
                "timeInForce": "GTC" if order_type == "Limit" else "IOC",
                "reduceOnly": reduce_only,
                "positionIdx": position_idx,
            }

            if order_type == "Limit" and price:
                params["price"] = str(price)

            if sl:
                params["stopLoss"] = str(sl)
                params["slTriggerBy"] = "MarkPrice"

            if tp:
                params["takeProfit"] = str(tp)
                params["tpTriggerBy"] = "MarkPrice"

            if comment:
                params["orderLinkId"] = f"smc_{int(time.time())}_{comment[:10]}"

            response = self.session.place_order(**params)

            if response["retCode"] == 0:
                order_id = response["result"]["orderId"]
                logger.info(
                    f"✅ Order placed | {symbol} {side} {qty} | "
                    f"SL:{sl} TP:{tp} | ID:{order_id}"
                )
                return response["result"]
            else:
                logger.error(f"❌ place_order failed: {response['retMsg']}")
                return None

        except Exception as e:
            logger.error(f"place_order exception [{symbol}]: {e}")
            return None

    def cancel_order(self, symbol: str, order_id: str) -> bool:
        """ยกเลิก Order"""
        try:
            response = self.session.cancel_order(
                category="linear",
                symbol=symbol,
                orderId=order_id,
            )
            return response["retCode"] == 0
        except Exception as e:
            logger.error(f"cancel_order failed: {e}")
            return False

    def cancel_all_orders(self, symbol: Optional[str] = None) -> bool:
        """ยกเลิก Order ทั้งหมด"""
        try:
            params = {"category": "linear"}
            if symbol:
                params["symbol"] = symbol
            else:
                params["settleCoin"] = "USDT"
            response = self.session.cancel_all_orders(**params)
            return response["retCode"] == 0
        except Exception as e:
            logger.error(f"cancel_all_orders failed: {e}")
            return False

    def close_position(self, symbol: str, side: str, size: float) -> Optional[Dict]:
        """ปิด Position (Market Order)"""
        close_side = "Sell" if side == "Buy" else "Buy"
        return self.place_order(
            symbol=symbol,
            side=close_side,
            qty=size,
            order_type="Market",
            reduce_only=True,
        )

    def modify_order_sl_tp(
        self,
        symbol: str,
        sl: Optional[float] = None,
        tp: Optional[float] = None,
    ) -> bool:
        """แก้ไข SL/TP ของ Position ที่เปิดอยู่"""
        try:
            params = {
                "category": "linear",
                "symbol": symbol,
            }
            if sl:
                params["stopLoss"] = str(sl)
            if tp:
                params["takeProfit"] = str(tp)

            response = self.session.set_trading_stop(**params)
            return response["retCode"] == 0
        except Exception as e:
            logger.error(f"modify_order_sl_tp failed: {e}")
            return False

    # ──────────────────────────────────────────
    # Instrument Info
    # ──────────────────────────────────────────

    def get_instrument_info(self, symbol: str) -> Optional[Dict]:
        """ดึงข้อมูล Symbol (min qty, tick size, etc.)"""
        try:
            response = self.session.get_instruments_info(
                category="linear",
                symbol=symbol,
            )
            if response["retCode"] == 0:
                return response["result"]["list"][0]
            return None
        except Exception as e:
            logger.error(f"get_instrument_info failed [{symbol}]: {e}")
            return None

    def get_min_qty(self, symbol: str) -> float:
        """ดึงค่า Minimum Order Quantity"""
        info = self.get_instrument_info(symbol)
        if info:
            return float(info["lotSizeFilter"]["minOrderQty"])
        return 0.001

    def get_qty_precision(self, symbol: str) -> int:
        """ดึงความละเอียดของ Quantity"""
        info = self.get_instrument_info(symbol)
        if info:
            qty_step = info["lotSizeFilter"]["qtyStep"]
            if "." in qty_step:
                return len(qty_step.split(".")[1])
        return 3
