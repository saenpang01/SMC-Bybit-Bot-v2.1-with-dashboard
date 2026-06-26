"""
Core: Data Fetcher
ดึงข้อมูล OHLCV จาก Bybit และแปลงเป็น pandas DataFrame
รองรับ Multi-Timeframe fetching พร้อมกัน
"""

import logging
import pandas as pd
import numpy as np
from typing import Dict, Optional, List
from datetime import datetime, timedelta

from core.bybit_client import BybitClient

logger = logging.getLogger(__name__)

# Bybit interval strings
INTERVAL_MAP = {
    "1m":   "1",
    "3m":   "3",
    "5m":   "5",
    "15m":  "15",
    "30m":  "30",
    "1h":   "60",
    "2h":   "120",
    "4h":   "240",
    "6h":   "360",
    "12h":  "720",
    "1d":   "D",
    "1w":   "W",
    "1M":   "M",
    # Direct API formats also accepted
    "60":   "60",
    "240":  "240",
    "D":    "D",
    "15":   "15",
}


class DataFetcher:
    """
    Multi-Timeframe OHLCV Data Fetcher
    ดึงข้อมูลจาก Bybit และแปลงเป็น DataFrame ที่ SMC library ใช้ได้
    """

    def __init__(self, client: BybitClient):
        self.client = client
        self._cache: Dict[str, pd.DataFrame] = {}
        self._cache_time: Dict[str, datetime] = {}
        self.cache_ttl = 30  # seconds

    def get_ohlcv(
        self,
        symbol: str,
        interval: str,
        limit: int = 300,
        use_cache: bool = True,
    ) -> Optional[pd.DataFrame]:
        """
        ดึง OHLCV data และแปลงเป็น pandas DataFrame
        
        Args:
            symbol: เช่น "BTCUSDT"
            interval: "15", "60", "240", "D" หรือ "15m", "1h", "4h", "1d"
            limit: จำนวน candles
            use_cache: ใช้ cache หากข้อมูลยังสด
        
        Returns:
            DataFrame with columns: [open, high, low, close, volume]
            Index: DatetimeIndex
        """
        # Normalize interval
        interval_key = INTERVAL_MAP.get(interval.lower(), interval)
        cache_key = f"{symbol}_{interval_key}"

        # Check cache
        if use_cache and cache_key in self._cache:
            age = (datetime.now() - self._cache_time[cache_key]).total_seconds()
            if age < self.cache_ttl:
                return self._cache[cache_key].copy()

        # Fetch from API
        klines = self.client.get_klines(
            symbol=symbol,
            interval=interval_key,
            limit=limit,
        )

        if not klines:
            logger.error(f"No klines returned for {symbol} {interval}")
            return None

        df = self._klines_to_df(klines)

        if df is not None and not df.empty:
            self._cache[cache_key] = df
            self._cache_time[cache_key] = datetime.now()
            logger.debug(f"Fetched {len(df)} candles: {symbol} {interval}")

        return df.copy() if df is not None else None

    def get_multi_timeframe(
        self,
        symbol: str,
        timeframes: Dict[str, str],  # {"htf": "240", "ltf": "60"}
        limits: Dict[str, int] = None,
    ) -> Dict[str, Optional[pd.DataFrame]]:
        """
        ดึง OHLCV หลาย Timeframe พร้อมกัน
        
        Args:
            symbol: เช่น "BTCUSDT"
            timeframes: dict ของ {name: interval}
            limits: dict ของ {name: limit} (optional)
        
        Returns:
            dict ของ {name: DataFrame}
        """
        if limits is None:
            limits = {}

        result = {}
        for name, interval in timeframes.items():
            limit = limits.get(name, 300)
            df = self.get_ohlcv(symbol, interval, limit)
            result[name] = df

        return result

    def load_from_csv(self, file_path: str) -> Optional[pd.DataFrame]:
        """โหลดข้อมูล OHLCV จากไฟล์ CSV"""
        try:
            df = pd.read_csv(file_path)
            # ปรับปรุงโครงสร้างให้เหมือนที่ get_klines ส่งมา
            # สมมติ csv มีคอลัมน์ [timestamp, open, high, low, close, volume]
            df["timestamp"] = pd.to_datetime(df["timestamp"])
            df.set_index("timestamp", inplace=True)
            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df.sort_index(inplace=True)
            logger.info(f"Loaded {len(df)} candles from {file_path}")
            return df
        except Exception as e:
            logger.error(f"Failed to load CSV {file_path}: {e}")
            return None

    def get_historical(
        self,
        symbol: str,
        interval: str,
        days_back: int = 365,
        csv_path: Optional[str] = None, # เพิ่ม option นี้
    ) -> Optional[pd.DataFrame]:
        """
        ดึงข้อมูลย้อนหลัง (สำหรับ Backtest)
        หากมี csv_path ให้โหลดจากไฟล์
        """
        if csv_path:
            return self.load_from_csv(csv_path)

        interval_key = INTERVAL_MAP.get(interval.lower(), interval)

        # Calculate how many candles we need
        minutes_per_candle = self._interval_to_minutes(interval_key)
        total_minutes = days_back * 24 * 60
        total_candles = int(total_minutes / minutes_per_candle)

        logger.info(
            f"Fetching {total_candles} candles ({days_back} days) "
            f"for {symbol} {interval}"
        )

        all_klines = []
        end_time = None
        max_per_request = 1000

        while total_candles > 0:
            limit = min(total_candles, max_per_request)
            klines = self.client.get_klines(
                symbol=symbol,
                interval=interval_key,
                limit=limit,
                end_time=end_time,
            )

            if not klines:
                break

            all_klines = klines + all_klines

            # Move end_time back for next request
            oldest_timestamp = int(klines[0][0])
            end_time = oldest_timestamp - 1

            total_candles -= limit

            if len(klines) < limit:
                break  # No more data

        if not all_klines:
            return None

        df = self._klines_to_df(all_klines)
        logger.info(f"Historical data: {len(df)} candles for {symbol} {interval}")
        return df

    def get_current_price(self, symbol: str) -> float:
        """ดึงราคาปัจจุบัน"""
        ticker = self.client.get_ticker(symbol)
        if ticker:
            return float(ticker.get("lastPrice", 0))
        return 0.0

    def clear_cache(self, symbol: Optional[str] = None):
        """ล้าง Cache"""
        if symbol:
            keys_to_delete = [k for k in self._cache if k.startswith(symbol)]
            for k in keys_to_delete:
                del self._cache[k]
                self._cache_time.pop(k, None)
        else:
            self._cache.clear()
            self._cache_time.clear()

    # ──────────────────────────────────────────
    # Internal helpers
    # ──────────────────────────────────────────

    def _klines_to_df(self, klines: list) -> Optional[pd.DataFrame]:
        """แปลง Bybit klines list เป็น pandas DataFrame"""
        if not klines:
            return None

        try:
            df = pd.DataFrame(
                klines,
                columns=["timestamp", "open", "high", "low", "close", "volume", "turnover"]
            )

            # Convert types
            df["timestamp"] = pd.to_datetime(df["timestamp"].astype(np.int64), unit="ms")
            df.set_index("timestamp", inplace=True)

            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = pd.to_numeric(df[col], errors="coerce")

            df.drop(columns=["turnover"], inplace=True, errors="ignore")

            # Remove duplicates and sort
            df = df[~df.index.duplicated(keep="last")]
            df.sort_index(inplace=True)

            # Drop rows with NaN in OHLCV
            df.dropna(subset=["open", "high", "low", "close"], inplace=True)

            return df

        except Exception as e:
            logger.error(f"_klines_to_df failed: {e}")
            return None

    def _interval_to_minutes(self, interval: str) -> int:
        """แปลง interval string เป็นนาที"""
        mapping = {
            "1": 1, "3": 3, "5": 5, "15": 15, "30": 30,
            "60": 60, "120": 120, "240": 240, "360": 360,
            "720": 720, "D": 1440, "W": 10080, "M": 43200,
        }
        return mapping.get(interval, 60)
