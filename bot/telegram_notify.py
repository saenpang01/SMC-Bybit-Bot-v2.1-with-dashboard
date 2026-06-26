import logging
import requests
from typing import Optional

logger = logging.getLogger(__name__)

class TelegramNotifier:
    def __init__(self, token: str, chat_id: str):
        self.token = token
        self.chat_id = chat_id
        self.base_url = f"https://api.telegram.org/bot{self.token}"

    def send_message(self, message: str):
        """ส่งข้อความผ่าน Telegram"""
        try:
            url = f"{self.base_url}/sendMessage"
            params = {"chat_id": self.chat_id, "text": message, "parse_mode": "Markdown"}
            response = requests.get(url, params=params)
            if response.status_code != 200:
                logger.error(f"Telegram error: {response.text}")
        except Exception as e:
            logger.error(f"Telegram exception: {e}")

    def notify_signal(self, setup: dict):
        """ส่งสัญญาณเทรดใหม่"""
        msg = (
            f"🚀 *SMC SIGNAL DETECTED* 🚀\n\n"
            f"🔹 *Symbol:* {setup.get('symbol')}\n"
            f"🔹 *Side:* {setup.get('side').upper()}\n"
            f"🔹 *Model:* {setup.get('entry_model')}\n\n"
            f"🎯 *Entry:* {setup.get('entry_price'):.4f}\n"
            f"🛑 *Stop Loss:* {setup.get('stop_loss'):.4f}\n"
            f"💰 *Take Profit:* {setup.get('take_profit'):.4f}\n\n"
            f"📊 *Net RR:* {setup.get('rr_ratio'):.2f}\n"
            f"📈 *Timeframe:* {setup.get('timeframe')}\n"
            f"───────────────\n"
            f"⚠️ *Status:* Waiting for execution..."
        )
        self.send_message(msg)

    def notify_order_filled(self, trade: dict):
        """แจ้งเมื่อเปิดออเดอร์สำเร็จ"""
        msg = (
            f"✅ *ORDER FILLED* ✅\n\n"
            f"🔹 *Symbol:* {trade.get('symbol')}\n"
            f"🔹 *Side:* {trade.get('side').upper()}\n"
            f"🔹 *Qty:* {trade.get('qty')}\n"
            f"🔹 *Price:* {trade.get('price')}\n"
            f"───────────────\n"
            f"🚀 *Bot is now monitoring the trade.*"
        )
        self.send_message(msg)

    def notify_daily_summary(self, stats: dict):
        """สรุปผลรายวัน"""
        msg = (
            f"📊 *DAILY TRADING SUMMARY* 📊\n\n"
            f"📅 *Date:* {stats.get('date')}\n"
            f"🔄 *Total Trades:* {stats.get('trades')}\n"
            f"✅ *Wins:* {stats.get('wins')}\n"
            f"❌ *Losses:* {stats.get('losses')}\n"
            f"💰 *Total PnL:* ${stats.get('total_pnl'):.2f}\n"
            f"📈 *Win Rate:* {stats.get('win_rate')}%\n"
            f"───────────────"
        )
        self.send_message(msg)
