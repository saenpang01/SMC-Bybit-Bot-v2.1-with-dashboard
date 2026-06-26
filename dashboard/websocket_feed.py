import logging
import asyncio
from core.bybit_client import BybitClient

logger = logging.getLogger(__name__)

class WebSocketFeed:
    """
    WebSocket feed สำหรับ Real-time price monitoring ใน Dashboard
    """
    def __init__(self, client: BybitClient):
        self.client = client

    async def run(self):
        logger.info("Starting WebSocket feed...")
        # การเชื่อมต่อ WebSocket ของ Bybit เพื่อ stream ราคา
        pass
