import base64
import sqlite3
import time
import hashlib
import hmac 
import json
import os
import requests
import threading
import urllib.request
from urllib.parse import parse_qsl, urlencode
from flask import Flask, jsonify, request, send_from_directory
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo


# SHU 3 TA QATORNI TO'LDIRING:
BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_CHAT_ID = "8218407629"
WEB_APP_URL = "https://new-watches.onrender.com" 

PAYME_MERCHANT_ID = "6b34e7a430f989e18f569734"
PAYME_SECRET_KEY = "SMbt#WGRIj2X3YtoWP5CD0O?WjdOARp25IAJ"

CLICK_SERVICE_ID = os.environ.get("CLICK_SERVICE_ID", "")
CLICK_MERCHANT_ID = os.environ.get("CLICK_MERCHANT_ID", "")
CLICK_SECRET_KEY = os.environ.get("CLICK_SECRET_KEY", "")

DB_PATH = "orders.db"

def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_user_id TEXT,
                customer_name TEXT,
                phone TEXT,
                region TEXT,
                address TEXT,
                payment_method TEXT,
                items_text TEXT,
                total_uzs INTEGER,
                status TEXT DEFAULT 'pending',
                payme_tx_id TEXT,
                created_at INTEGER
            )
        """)

init_db()


app = Flask(__name__)
bot = telebot.TeleBot(BOT_TOKEN)

@bot.message_handler(commands=["start"])
def send_welcome(message):
    markup = InlineKeyboardMarkup()
    web_app = WebAppInfo(url=WEB_APP_URL)
    markup.add(InlineKeyboardButton(text="⌚ Do'konni ochish", web_app=web_app))
    
    welcome_text = (
        "Assalomu alaykum! <b>New Watches</b> rasmiy onlayn do'koniga xush kelibsiz! ⌚️✨\n\n"
        "Bu yerda siz o'zingiz va yaqinlaringiz uchun eng so'nggi rusumdagi, sifatli va zamonaviy soatlarni hamyonbop narxlarda topishingiz mumkin.\n\n"
        "<b>Nima uchun aynan bizni tanlashadi?</b>\n"
        "• 💎 <b>Keng assortiment:</b> Klassik, sport va aqlli (smart) soatlarning eng sara modellari;\n"
        "• 🛡️ <b>Yuqori sifat va kafolat:</b> Har bir soat jo'natilishidan oldin sinchiklab tekshiriladi;\n"
        "• 🚚 <b>Tezkor yetkazib berish:</b> Toshkent shahri va O'zbekistonning barcha viloyatlariga qisqa muddatda yetkazib beramiz;\n"
        "• 💳 <b>Qulay to'lov:</b> Naqd pul yoki karta orqali o'zingizga qulay usulda to'lov qilish imkoniyati.\n\n"
        "Katalogni ko'rish, soatlarning xususiyatlari bilan tanishish va bir necha soniya ichida buyurtma berish uchun pastdagi <b>\"⌚ Do'konni ochish\"</b> tugmasini bosing 👇"
    )
    
    bot.send_message(
        message.chat.id,
        welcome_text,
        parse_mode="HTML",
        reply_markup=markup
    )



def run_bot():
    bot.infinity_polling(skip_pending=True)


def verify_telegram_init_data(init_data: str, bot_token: str) -> dict | None:
    if not init_data:
        return None
    parsed = dict(parse_qsl(init_data, strict_parsing=True))
    received_hash = parsed.pop("hash", None)
    if not received_hash:
        return None

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calc_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(calc_hash, received_hash):
        return None
    return parsed


def tg_send_message(chat_id: str | int, text: str):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = json.dumps({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML"
    }).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10)

def notify_order_paid(order_id: int, provider: str):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not order or order["status"] == "paid":
            return
        conn.execute("UPDATE orders SET status = 'paid' WHERE id = ?", (order_id,))

    tg_send_message(ADMIN_CHAT_ID, f"✅ <b>TO'LOV QABUL QILINDI ({provider}) — #{order['id']}</b>\n💰 Summa: {order['total_uzs']:,} so'm".replace(",", " "))
    if order["tg_user_id"]:
        tg_send_message(order["tg_user_id"], f"✅ Buyurtmangiz (#{order['id']}) uchun to'lov qabul qilindi!")



@app.route("/")
def home():
    return send_from_directory(".", "index.html")

@app.route("/<path:filename>")
def serve_static(filename):
    return send_from_directory(".", filename)


@app.route("/api/order", methods=["POST"])
def receive_order():
    data = request.get_json(silent=True) or {}
    init_data = data.get("initData", "")

    tg_user = {}
    if init_data and "BU_YERGA" not in BOT_TOKEN:
        verified = verify_telegram_init_data(init_data, BOT_TOKEN)
        if not verified:
            return jsonify({"ok": False, "error": "Telegram imzosi noto'g'ri"}), 403
        if "user" in verified:
            tg_user = json.loads(verified["user"])

    cust = data.get("customer", {})
    items = data.get("items", [])
    total = data.get("total", 0)

    items_text = "\n".join(
        f"• <b>{i.get('brand', '')} {i['name']}</b> ({i['color']}) × {i['qty']} = {i['price'] * i['qty']:,} so'm".replace(",", " ")
        for i in items
    )
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute(
            "INSERT INTO orders (tg_user_id, customer_name, phone, region, address, payment_method, items_text, total_uzs, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(tg_user.get("id", "")), cust.get("name"), cust.get("phone"), cust.get("region"), cust.get("address") or "-", cust.get("payment"), items_text, int(total), int(time.time()))
        )
        order_id = cur.lastrowid

    payment = (cust.get("payment") or "").lower()
    payment_url = None
    if "payme" in payment and PAYME_MERCHANT_ID:
        params = f"m={PAYME_MERCHANT_ID};ac.order_id={order_id};a={int(total) * 100};c={WEB_APP_URL}"
        payment_url = "https://test.paycom.uz/" + base64.b64encode(params.encode()).decode()
    elif "click" in payment and CLICK_SERVICE_ID and CLICK_MERCHANT_ID:
        query = urlencode({"service_id": CLICK_SERVICE_ID, "merchant_id": CLICK_MERCHANT_ID, "amount": int(total), "transaction_param": order_id, "return_url": WEB_APP_URL})
        payment_url = f"https://my.click.uz/services/pay?{query}"

    user_link = f"@{tg_user['username']}" if tg_user.get("username") else f"ID: {tg_user.get('id', 'Noma`lum')}"

    admin_msg = (
        f"⌚️ <b>YANGI BUYURTMA — NEW WATCHES</b>\n\n"
        f"👤 <b>Mijoz:</b> {cust.get('name')}\n"
        f"🆔 <b>Telegram:</b> {user_link}\n"
        f"📞 <b>Tel:</b> {cust.get('phone')}\n"
        f"📍 <b>Hudud:</b> {cust.get('region')}, {cust.get('address') or '-'}\n"
        f"💳 <b>To'lov:</b> {cust.get('payment')}\n\n"
        f"🛍 <b>Tanlangan soatlar:</b>\n{items_text}\n\n"
        f"💰 <b>Jami summa:</b> {total:,} so'm".replace(",", " ")
    )

    try:
        if "BU_YERGA" not in BOT_TOKEN and "BU_YERGA" not in ADMIN_CHAT_ID:
            tg_send_message(ADMIN_CHAT_ID, admin_msg)
                    if tg_user.get("id"):
            if payment_url:
                pay_markup = {"inline_keyboard": [[{"text": "💳 To'lovni amalga oshirish", "url": payment_url}]]}
                requests.post(
                    "https://telegram.org" + BOT_TOKEN + "/sendMessage",
                    json={
                        "chat_id": tg_user["id"],
                        "text": f"💳 <b>Buyurtma #{order_id} tayyor!</b>\n\nJami summa: <b>{total:,} so'm</b>\nTo'lovni yakunlash uchun quyidagi tugmani bosing:".replace(",", " "),
                        "parse_mode": "HTML",
                        "reply_markup": pay_markup
                    },
                    timeout=10
                )
            else:
                tg_send_message(
                    tg_user["id"],
                    f"✅ <b>Buyurtmangiz qabul qilindi!</b>\n\nTez orada <b>New Watches</b> menejeri siz bilan bog'lanadi.\nJami: {total:,} so'm".replace(",", " ")
                )

    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

        return jsonify({"ok": True, "order_id": order_id, "payment_url": payment_url})


@app.route("/api/payme", methods=["POST"])
def payme_webhook():
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Basic ") or not PAYME_SECRET_KEY:
        return jsonify({"error": {"code": -32504, "message": "Unauthorized"}})

    try:
        decoded = base64.b64decode(auth.split(" ", 1)[1]).decode("utf-8")
        _, password = decoded.split(":", 1)
        if password != PAYME_SECRET_KEY:
            return jsonify({"error": {"code": -32504, "message": "Invalid key"}})
    except Exception:
        return jsonify({"error": {"code": -32504, "message": "Auth error"}})

    body = request.get_json(silent=True) or {}
    method = body.get("method")
    params = body.get("params", {})
    req_id = body.get("id")
    order_id = params.get("account", {}).get("order_id")

    if method == "CheckPerformTransaction":
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not order:
            return jsonify({"id": req_id, "error": {"code": -31050, "message": {"uz": "Buyurtma topilmadi"}}})
        if int(params.get("amount", 0)) != order["total_uzs"] * 100:
            return jsonify({"id": req_id, "error": {"code": -31001, "message": {"uz": "Summa noto'g'ri"}}})
        return jsonify({"id": req_id, "result": {"allow": True}})

    elif method == "CreateTransaction":
        tx_id = params.get("id")
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not order:
                return jsonify({"id": req_id, "error": {"code": -31050, "message": {"uz": "Buyurtma topilmadi"}}})
            conn.execute("UPDATE orders SET payme_tx_id = ? WHERE id = ?", (tx_id, order_id))
        return jsonify({"id": req_id, "result": {"create_time": params.get("time"), "transaction": str(order_id), "state": 1}})

    elif method == "PerformTransaction":
        tx_id = params.get("id")
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            order = conn.execute("SELECT * FROM orders WHERE payme_tx_id = ?", (tx_id,)).fetchone()
        if not order:
            return jsonify({"id": req_id, "error": {"code": -31003, "message": {"uz": "Tranzaksiya topilmadi"}}})
        notify_order_paid(order["id"], "Payme")
        return jsonify({"id": req_id, "result": {"transaction": str(order["id"]), "perform_time": int(time.time() * 1000), "state": 2}})

    elif method == "CancelTransaction":
        return jsonify({"id": req_id, "result": {"transaction": str(params.get("id")), "cancel_time": int(time.time() * 1000), "state": -1}})

    elif method == "CheckTransaction":
        return jsonify({"id": req_id, "result": {"create_time": int(time.time() * 1000), "perform_time": 0, "cancel_time": 0, "transaction": str(params.get("id")), "state": 1}})

    return jsonify({"id": req_id, "error": {"code": -32601, "message": "Method not found"}})


def verify_click_sign(form_data, is_complete=False):
    sign_str = (
        f"{form_data.get('click_trans_id', '')}"
        f"{form_data.get('service_id', '')}"
        f"{CLICK_SECRET_KEY}"
        f"{form_data.get('merchant_trans_id', '')}"
        f"{form_data.get('merchant_prepare_id', '') if is_complete else ''}"
        f"{form_data.get('amount', '')}"
        f"{form_data.get('action', '')}"
        f"{form_data.get('sign_time', '')}"
    )
    return hashlib.md5(sign_str.encode("utf-8")).hexdigest() == form_data.get("sign_string")


@app.route("/api/click/prepare", methods=["POST"])
def click_prepare():
    f = request.form
    if not CLICK_SECRET_KEY or not verify_click_sign(f, is_complete=False):
        return jsonify({"error": -1, "error_note": "SIGN CHECK FAILED!"})

    order_id = f.get("merchant_trans_id")
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()

    if not order:
        return jsonify({"error": -5, "error_note": "Order not found"})
    if float(f.get("amount", 0)) != float(order["total_uzs"]):
        return jsonify({"error": -2, "error_note": "Incorrect parameter amount"})

    return jsonify({
        "click_trans_id": f.get("click_trans_id"),
        "merchant_trans_id": order_id,
        "merchant_prepare_id": order_id,
        "error": 0,
        "error_note": "Success",
    })


@app.route("/api/click/complete", methods=["POST"])
def click_complete():
    f = request.form
    if not CLICK_SECRET_KEY or not verify_click_sign(f, is_complete=True):
        return jsonify({"error": -1, "error_note": "SIGN CHECK FAILED!"})

    order_id = f.get("merchant_trans_id")
    if int(f.get("error", 0)) < 0:
        return jsonify({"error": -9, "error_note": "Transaction cancelled"})

    notify_order_paid(int(order_id), "Click")
    return jsonify({
        "click_trans_id": f.get("click_trans_id"),
        "merchant_trans_id": order_id,
        "merchant_confirm_id": order_id,
        "error": 0,
        "error_note": "Success",
    })




if __name__ == "__main__":
    threading.Thread(target=run_bot, daemon=True).start()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
