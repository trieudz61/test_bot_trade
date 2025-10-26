# Main.py
import time
import numpy as np
import pandas as pd
import logging
import requests
from datetime import datetime, timedelta
from binance.client import Client
from binance.enums import ORDER_TYPE_MARKET, SIDE_BUY, SIDE_SELL  # Chỉ import những cái cần thiết

# ==============================
# CẤU HÌNH NGƯỜI DÙNG
# ==============================
API_KEY = '7eszsiJV7EydXv6Z9FnH0WwaGFNN6JPZnqMzj1t4ReKFxpiGM2AHh5KFIxeTyOPB'
API_SECRET = 'JO0rS4IdG2GE0Zi3n5VmRJ6ju8YgHZ0CIMoSbx0FZwbTpDtPze1UxeEASB7Q5HQT'
USE_TESTNET = True

# Telegram (⚠️ Điền thông tin của bạn!)
TELEGRAM_BOT_TOKEN = '8400823423:AAHiTFSgadVgkCCNfyLIekcjJv2OKb0xqkg'
TELEGRAM_CHAT_ID = '8396887451'

SYMBOL = 'BTCUSDT'
INTERVAL_15M = Client.KLINE_INTERVAL_15MINUTE
INTERVAL_1H = Client.KLINE_INTERVAL_1HOUR

# Chiến lược
RSI_WINDOW = 14
OVERSOLD = 35
OVERBOUGHT = 65
EMA_SHORT = 50
EMA_LONG = 200
ATR_WINDOW = 14
MIN_ATR_THRESHOLD = 50

# Risk management
RISK_PER_TRADE = 0.015
RISK_REWARD_RATIO = 2.0
MIN_NOTIONAL = 5.0

HIGH_IMPACT_DATES = [
    "2025-10-31",
    "2025-11-07",
    "2025-11-15",
]

# ==============================
# KHỞI TẠO
# ==============================
if USE_TESTNET:
    client = Client(API_KEY, API_SECRET, testnet=True)
    print("✅ Chạy trên BINANCE TESTNET")
else:
    client = Client(API_KEY, API_SECRET)
    print("⚠️ CẢNH BÁO: Tài khoản THẬT")

EXCHANGE_INFO = client.futures_exchange_info()

logging.basicConfig(
    filename='trading_log_v3.csv',
    level=logging.INFO,
    format='%(asctime)s, %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

# ==============================
# HÀM GỬI TELEGRAM
# ==============================
def send_telegram_message(text):
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            'chat_id': TELEGRAM_CHAT_ID,
            'text': text,
            'parse_mode': 'HTML'
        }
        requests.post(url, data=payload, timeout=10)
    except Exception as e:
        print(f"❌ Lỗi gửi Telegram: {e}")

# ==============================
# CÁC HÀM HỖ TRỢ
# ==============================
def get_klines(symbol, interval, limit=250):
    klines = client.futures_klines(symbol=symbol, interval=interval, limit=limit)
    df = pd.DataFrame(klines, columns=[
        'open_time', 'open', 'high', 'low', 'close', 'volume',
        'close_time', 'qav', 'num_trades', 'taker_base', 'taker_quote', 'ignore'
    ])
    for col in ['open', 'high', 'low', 'close', 'volume']:
        df[col] = df[col].astype(float)
    return df

def calculate_ema(prices, window):
    return prices.ewm(span=window, adjust=False).mean().iloc[-1]

def calculate_atr(df, window=14):
    df = df.copy()
    df['hl'] = df['high'] - df['low']
    df['hc'] = abs(df['high'] - df['close'].shift())
    df['lc'] = abs(df['low'] - df['close'].shift())
    df['tr'] = df[['hl', 'hc', 'lc']].max(axis=1)
    atr = df['tr'].rolling(window=window).mean().iloc[-1]
    return atr if not pd.isna(atr) else 0

def calculate_rsi(prices, window=14):
    delta = prices.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=window).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=window).mean()
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    return rsi.iloc[-1] if not pd.isna(rsi.iloc[-1]) else 50

def round_to_tick_size(value, symbol_info, symbol):
    for s in symbol_info['symbols']:
        if s['symbol'] == symbol:
            filters = {f['filterType']: f for f in s['filters']}
            tick_size = float(filters['PRICE_FILTER']['tickSize'])
            return round(value / tick_size) * tick_size
    return value

def round_to_step_size(quantity, symbol_info, symbol):
    for s in symbol_info['symbols']:
        if s['symbol'] == symbol:
            filters = {f['filterType']: f for f in s['filters']}
            step_size = float(filters['LOT_SIZE']['stepSize'])
            precision = int(round(-np.log10(step_size), 0))
            return round(quantity - (quantity % step_size), precision)
    return quantity

def get_position_size(entry_price, sl_price, account_balance):
    risk_usd = account_balance * RISK_PER_TRADE
    risk_per_unit = abs(entry_price - sl_price)
    if risk_per_unit == 0:
        return 0
    qty = risk_usd / risk_per_unit
    qty = round_to_step_size(qty, EXCHANGE_INFO, SYMBOL)
    return qty

def has_open_position():
    positions = client.futures_position_information(symbol=SYMBOL)
    for pos in positions:
        amt = float(pos['positionAmt'])
        if amt > 0:
            return True, 'LONG', float(pos['entryPrice'])
        elif amt < 0:
            return True, 'SHORT', float(pos['entryPrice'])
    return False, None, 0

def is_near_high_impact():
    now = datetime.utcnow()
    for date_str in HIGH_IMPACT_DATES:
        event_time = datetime.strptime(date_str, '%Y-%m-%d').replace(hour=12, minute=30)
        if abs((now - event_time).total_seconds()) < 3600:
            return True
    return False

# ==============================
# VÒNG LẶP CHÍNH
# ==============================
print("🚀 Bot v3 + Telegram (ĐÃ SỬA LỖI) đã khởi động...")
send_telegram_message(f"🟢 <b>Bot {SYMBOL} đã khởi động!</b>\nMôi trường: {'TESTNET' if USE_TESTNET else 'THẬT'}")

while True:
    try:
        if has_open_position()[0]:
            time.sleep(45)
            continue

        if is_near_high_impact():
            msg = "⏸️ <b>Tạm dừng giao dịch</b>\nGần sự kiện kinh tế quan trọng!"
            print(msg.replace('<b>', '').replace('</b>', ''))
            send_telegram_message(msg)
            time.sleep(300)
            continue

        df_15m = get_klines(SYMBOL, INTERVAL_15M)
        if len(df_15m) < 250:
            time.sleep(60)
            continue

        price = df_15m['close'].iloc[-1]
        rsi = calculate_rsi(df_15m['close'], RSI_WINDOW)
        ema50_15m = calculate_ema(df_15m['close'], 50)
        ema200_15m = calculate_ema(df_15m['close'], 200)
        atr = calculate_atr(df_15m, ATR_WINDOW)

        avg_vol_20 = df_15m['volume'][-20:].mean()
        current_vol = df_15m['volume'].iloc[-1]
        if current_vol < avg_vol_20 * 0.8:
            print("📉 Volume thấp — bỏ qua tín hiệu")
            time.sleep(45)
            continue

        df_1h = get_klines(SYMBOL, INTERVAL_1H, limit=250)
        if len(df_1h) < 250:
            time.sleep(60)
            continue
        ema50_1h = calculate_ema(df_1h['close'], 50)
        ema200_1h = calculate_ema(df_1h['close'], 200)
        price_1h = df_1h['close'].iloc[-1]

        if price > ema50_15m > ema200_15m:
            trend_15m = "UPTREND"
        elif price < ema50_15m < ema200_15m:
            trend_15m = "DOWNTREND"
        else:
            trend_15m = "SIDEWAYS"

        if price_1h > ema50_1h > ema200_1h:
            trend_1h = "UPTREND"
        elif price_1h < ema50_1h < ema200_1h:
            trend_1h = "DOWNTREND"
        else:
            trend_1h = "SIDEWAYS"

        if trend_15m != trend_1h or trend_15m == "SIDEWAYS":
            print(f"🔄 Xu hướng 15m ({trend_15m}) ≠ 1H ({trend_1h}) — bỏ qua")
            time.sleep(45)
            continue

        if atr < MIN_ATR_THRESHOLD:
            print("⏸️ ATR quá thấp — thị trường sideways")
            time.sleep(45)
            continue

        account = client.futures_account()
        balance = float(account['availableBalance'])

        print(f"[{datetime.now().strftime('%H:%M')}] Giá: {price:,.2f} | RSI: {rsi:.1f} | Vol: {current_vol:,.0f} | Xu hướng: {trend_15m}")

        # === LONG ===
        if trend_15m == "UPTREND" and rsi < OVERSOLD:
            sl_raw = price - 1.5 * atr
            tp_raw = price + RISK_REWARD_RATIO * 1.5 * atr
            sl = round_to_tick_size(sl_raw, EXCHANGE_INFO, SYMBOL)
            tp = round_to_tick_size(tp_raw, EXCHANGE_INFO, SYMBOL)

            qty = get_position_size(price, sl, balance)
            if qty <= 0 or qty * price < MIN_NOTIONAL:
                print("❌ Khối lượng hoặc giá trị giao dịch quá nhỏ")
                time.sleep(45)
                continue

            try:
                client.futures_create_order(symbol=SYMBOL, side=SIDE_BUY, type=ORDER_TYPE_MARKET, quantity=qty)
                client.futures_create_order(symbol=SYMBOL, side=SIDE_SELL, type='TAKE_PROFIT_MARKET', stopPrice=tp, closePosition=True)
                client.futures_create_order(symbol=SYMBOL, side=SIDE_SELL, type='STOP_MARKET', stopPrice=sl, closePosition=True)

                msg = (
                    f"✅ <b>MỞ LỆNH LONG</b>\n"
                    f"🔹 Cặp: {SYMBOL}\n"
                    f"💰 Giá vào: {price:,.2f}\n"
                    f"🛑 SL: {sl:,.2f}\n"
                    f"🎯 TP: {tp:,.2f}\n"
                    f"📊 Khối lượng: {qty}\n"
                    f"💼 Số dư khả dụng: ${balance:,.2f}"
                )
                print("✅ LONG executed")
                send_telegram_message(msg)
                logging.info(f"LONG,{price},{sl},{tp},{qty},{balance}")

            except Exception as e:
                err_msg = f"❌ <b>Lỗi LONG</b>: {str(e)[:200]}"
                print(err_msg.replace('<b>', '').replace('</b>', ''))
                send_telegram_message(err_msg)
                logging.error(f"ORDER_FAIL,LONG,{e}")

        # === SHORT ===
        elif trend_15m == "DOWNTREND" and rsi > OVERBOUGHT:
            sl_raw = price + 1.5 * atr
            tp_raw = price - RISK_REWARD_RATIO * 1.5 * atr
            sl = round_to_tick_size(sl_raw, EXCHANGE_INFO, SYMBOL)
            tp = round_to_tick_size(tp_raw, EXCHANGE_INFO, SYMBOL)

            qty = get_position_size(price, sl, balance)
            if qty <= 0 or qty * price < MIN_NOTIONAL:
                print("❌ Khối lượng hoặc giá trị giao dịch quá nhỏ")
                time.sleep(45)
                continue

            try:
                client.futures_create_order(symbol=SYMBOL, side=SIDE_SELL, type=ORDER_TYPE_MARKET, quantity=qty)
                client.futures_create_order(symbol=SYMBOL, side=SIDE_BUY, type='TAKE_PROFIT_MARKET', stopPrice=tp, closePosition=True)
                client.futures_create_order(symbol=SYMBOL, side=SIDE_BUY, type='STOP_MARKET', stopPrice=sl, closePosition=True)

                msg = (
                    f"✅ <b>MỞ LỆNH SHORT</b>\n"
                    f"🔹 Cặp: {SYMBOL}\n"
                    f"💰 Giá vào: {price:,.2f}\n"
                    f"🛑 SL: {sl:,.2f}\n"
                    f"🎯 TP: {tp:,.2f}\n"
                    f"📊 Khối lượng: {qty}\n"
                    f"💼 Số dư khả dụng: ${balance:,.2f}"
                )
                print("✅ SHORT executed")
                send_telegram_message(msg)
                logging.info(f"SHORT,{price},{sl},{tp},{qty},{balance}")

            except Exception as e:
                err_msg = f"❌ <b>Lỗi SHORT</b>: {str(e)[:200]}"
                print(err_msg.replace('<b>', '').replace('</b>', ''))
                send_telegram_message(err_msg)
                logging.error(f"ORDER_FAIL,SHORT,{e}")

        time.sleep(45)

    except Exception as e:
        err_msg = f"🔥 <b>LỖI HỆ THỐNG</b>: {str(e)[:200]}"
        print(err_msg.replace('<b>', '').replace('</b>', ''))
        send_telegram_message(err_msg)
        logging.error(f"SYSTEM_ERROR,{e}")
        time.sleep(60)