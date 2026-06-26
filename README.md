# SMC Bybit Trading Bot V2.1

ระบบเทรดคริปโตอัตโนมัติอ้างอิงกลยุทธ์ Smart Money Concepts (SMC) เชื่อมต่อกับ Bybit API (USDT Linear Perpetual) พร้อมแสดงผลข้อมูลแบบ Realtime ผ่านทาง Web Dashboard

---

## 🚀 ฟีเจอร์หลัก
1. **Multi-Timeframe SMC Analysis:** วิเคราะห์โครงสร้างราคาด้วย HTF (1H) และ LTF (15M/5M) ค้นหาจุดกลับตัว BOS, CHoCH, Swing High/Low และโซน Demand/Supply (Order Block/FVG)
2. **5-Rule Pure Mechanical Filter:** สแกนกรองโซนด้วยทฤษฎี Discount/Premium (Fibonacci 50%), Liquidity Sweep และ CHoCH Entry Model อย่างเข้มงวด
3. **Risk Management System:** จำกัดความเสี่ยงสูงสุด 1% ต่อไม้โดยคำนวณขนาดสัญญาร่วมกับระยะห่างของ SL อัตโนมัติ พร้อมระบบกรองคำสั่งหากอัตราส่วน Reward:Risk ต่ำกว่า 1.5
4. **Interactive Dashboard:** หน้าต่างควบคุมดีไซน์แบบ Glassmorphism แสดงราคาสด, บันทึกการส่งคำสั่งซื้อขายล่าสุด, ข้อมูล Balance, และหน้าต่างกราฟ Lightweight Charts แสดงผลโครงสร้าง SMC และ Order Block
5. **Backtest Engine & Live Tester:** มีฟังก์ชันรันทดสอบย้อนหลังผ่านชุดข้อมูล CSV และชุดคำสั่งทดสอบยิงออเดอร์ Market เผื่อทดสอบการทำงานของ API

---

## 🛠️ วิธีการติดตั้งและตั้งค่าก่อนใช้งาน

### 1. ติดตั้ง Library พื้นฐาน
ติดตั้ง Python 3.10 ขึ้นไป และเปิดใช้งาน Terminal ติดตั้งส่วนขยายผ่าน requirements:
```bash
pip install -r requirements.txt
```

### 2. ตั้งค่าการเชื่มต่อ API
1. คัดลอกไฟล์ `config.example.yaml` และเปลี่ยนชื่อเป็น `config.yaml`
2. ใส่ Bybit API Key และ API Secret ของคุณในโครงสร้างด้านบน:
```yaml
bybit:
  api_key: "YOUR_API_KEY"
  api_secret: "YOUR_API_SECRET"
  testnet: false  # true = Testnet (เดโม) | false = Mainnet (เงินจริง)
```
*(โปรดเปิดใช้งาน **Hedge Mode** และ **Unified Trading Account** บนหน้าหลัก Bybit ของคุณเพื่อการเชื่อมโยงข้อมูลคำสั่งซื้อขายที่ถูกต้อง)*

---

## 🎮 คำสั่งสำหรับการใช้งาน

*   **เปิด Web Dashboard (พอร์ต 8080):**
    ```bash
    python main.py dashboard
    ```
*   **เปิดระบบ Auto Trading Bot (ส่งคำสั่งซื้อขายจริง):**
    ```bash
    python main.py bot
    ```
*   **สั่งให้ระบบแสกนราคาตลาดรอบปัจจุบันทันที (สแกนครั้งเดียว):**
    ```bash
    python main.py scan
    ```
*   **จำลองการทำงาน Backtest ด้วยไฟล์ข้อมูล CSV:**
    ```bash
    python main.py backtest --symbol SOLUSDT --htf_csv SOLUSDT_15min_June2026_Full.csv --ltf_csv SOLUSDT_5min_June2026_Full.csv
    ```
