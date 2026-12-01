# -*- coding: utf-8 -*-
"""
Premium Telegram Earn / Referral Bot  (Nagad)
- Captcha + loading animations
- Force-join channels (unlimited, admin controlled)
- Referral reward, 24h bonus, gift codes
- Nagad wallet + withdraw (private admin channel + public payout channel)
- Leaderboard, statistics
- Full admin panel (/admin): users, balance, ban, channels, settings,
  texts, images, gift codes, broadcast, clone bot
Hosting: GitHub -> Render (see README.md)
Database: Firebase Realtime Database (store.py)
"""
import io
import os
import re
import time
import html
import random
import logging
import secrets
import threading
from urllib.parse import quote

import telebot
from telebot import types
from PIL import Image, ImageDraw, ImageFont, ImageFilter

import keep_alive
from store import Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("bot")

# ───────────────────────── ENV ─────────────────────────
BOT_TOKEN = os.environ["BOT_TOKEN"]
def _read_admin_ids():
    ids = []
    for name in ("ADMIN_IDS", "ADMIN_ID", "ADMIN"):
        for x in re.findall(r"\d+", os.environ.get(name, "")):
            if int(x) not in ids:
                ids.append(int(x))
    return ids


ADMIN_IDS = _read_admin_ids()
# Render নিজে RENDER_EXTERNAL_URL দেয় (self-ping এর জন্য) — আলাদা কিছু দিতে হবে না
BASE_URL = os.environ.get("BASE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or ""

mongo = None   # main এ তৈরি হবে (Store)
master = None
BOTS = {}  # bot_id -> {"db": db}

# ───────────────────── STYLE HELPERS ─────────────────────
_SC = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ"))


def sc(t):
    """small-caps premium font"""
    return "".join(_SC.get(ch, ch) for ch in t.lower())


def circled(n):
    c = "⓪①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
    return c[n] if 0 <= n < len(c) else "(%d)" % n


def esc(x):
    return html.escape(str(x or ""))


def money(x):
    return "%g ৳" % round(float(x or 0), 2)


def num(x):
    x = round(float(x), 2)
    return int(x) if x == int(x) else x


class Safe(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def fmt_time(sec):
    sec = max(0, int(sec))
    return "%dh %dm %ds" % (sec // 3600, sec % 3600 // 60, sec % 60)


EFFECT_CONFETTI = "5046509860389126442"
LOAD_DEFAULT = ("Bot Opening",)
CAPTCHA_STAGES = ("কোড যাচাই হচ্ছে", "আপনি মানুষ কিনা যাচাই হচ্ছে", "Bot Opening")
SPIN = "◐◓◑◒"


def pbar(p, n=10):
    f = max(0, min(n, int(round(p * n / 100.0))))
    return "▰" * f + "▱" * (n - f)

BTN = {
    "bal": "👨‍💻 " + sc("profile"), "ref": "⚡ " + sc("referral link"), "wd": "💥 " + sc("withdraw"),
    "crt": "🤖 " + sc("bot creator"), "wal": "👛 " + sc("wallet"), "bon": "🎁 " + sc("bonus"),
    "gift": "🎟 " + sc("bonus code"), "lead": "🏆 " + sc("leaderboard"), "stat": "📊 " + sc("statistics"),
    "adm": "🛠 " + sc("admin panel"),
}
# হোম মেনুর সাজানো (প্রতি লাইনে যে বাটনগুলো থাকবে)
MENU_ROWS = (("bal", "ref"), ("wd", "crt"), ("wal", "bon"), ("gift", "lead"), ("stat",))
# পুরোনো কিবোর্ড বাটনের লেখা (যাদের কিবোর্ড এখনো আপডেট হয়নি তাদের জন্য)
LEGACY_BTN = {
    "💎 Balance": "bal", "💰 Balance": "bal", "👥 Referral": "ref", "🤝 Referral": "ref",
    "👛 Wallet": "wal", "💳 Wallet": "wal", "💸 Withdraw": "wd", "📤 Withdraw": "wd",
    "🎁 Bonus": "bon", "🎟 Bonus Code": "gift", "🎀 Bonus Code": "gift", "🏆 Leaderboard": "lead",
    "📈 Statistics": "stat", "📊 Statistics": "stat", "🤖 Bot Creator": "crt",
    "🛠 Admin Panel": "adm", "⚙️ Admin Panel": "adm",
}
# প্রতিটি অপশনে ক্লিক করলে যে লোডিং দেখাবে
OPTION_LOADING = {
    "bal": "Loading Profile", "ref": "Creating Referral Link", "wd": "Opening Withdraw",
    "crt": "Loading Creator", "wal": "Opening Wallet", "bon": "Checking Bonus",
    "gift": "Opening Bonus Code", "lead": "Loading Leaderboard", "stat": "Loading Statistics",
}

DEFAULTS = {
    "ref_reward": 2, "min_withdraw": 20, "bonus_amount": 1, "bonus_hours": 24,
    "priv_ch": "", "pub_ch": "", "captcha_on": True,
}

# ───────── all texts (admin can edit every one from panel) ─────────
# placeholders: {name} {id} {balance} {refs} {reward} {link} {min} {amount} {number} {time} {wallet} {masked}
TEXTS = {
    "captcha_ask": "🔐 <b>" + sc("human verification") + "</b>\n\n<blockquote>🧩 নিচের ছবির কোডটি হুবহু লিখে পাঠান।</blockquote>\n✍️ <b>Enter the captcha:</b>",
    "captcha_wrong": "❌ <b>ভুল কোড!</b>\nনতুন ক্যাপচা পাঠানো হলো, আবার চেষ্টা করুন।",
    "captcha_ok": "✅ Captcha Verified",
    "banned": "⛔ <b>আপনাকে এই বট থেকে ব্যান করা হয়েছে।</b>",
    "join": "🚫 <b>" + sc("if you want to continue using this bot, you need to join the channels below:") + "</b>\n\n<blockquote>সবগুলো চ্যানেলে Join করার পর 🏠 <b>" + sc("menu") + "</b> বাটনে ক্লিক করুন 👇</blockquote>",
    "join_fail": "❌ আগে সব Channel Join করুন!",
    "home": "🏡 <b>" + sc("bot home dashboard") + "</b>\n\n▫️ <b>" + sc("available balance") + ":</b> <code>{balance}</code>\n\n💬 <b>" + sc("distribution") + ":</b> " + sc("instant wallet") + "\n<blockquote>নিচের মেনু থেকে অপশন বেছে নিন 👇</blockquote>",
    "profile": "👨‍💻 <b>" + sc("profile") + "</b>\n\n<blockquote>🙋 <b>" + sc("name") + ":</b> {name}\n🆔 <b>" + sc("user id") + ":</b> <code>{id}</code>\n💰 <b>" + sc("balance") + ":</b> {balance}\n👥 <b>" + sc("referrals") + ":</b> {refs}\n📱 <b>" + sc("wallet") + ":</b> {wallet}</blockquote>",
    "referral": "⚡ <b>" + sc("referral link") + "</b>\n\n<blockquote>👤 <b>" + sc("user") + ":</b> {name}\n👥 <b>" + sc("referrals") + ":</b> {refs}\n💰 <b>" + sc("reward") + ":</b> {reward} / " + sc("referral") + "\n🔗 <b>" + sc("your link") + ":</b>\n{link}</blockquote>",
    "new_ref": "🎉 <b>নতুন রেফার!</b>\n<blockquote>আপনার লিংকে একজন জয়েন করেছে।\n💰 Reward: <b>{reward}</b> যোগ হয়েছে।</blockquote>",
    "wallet_info": "🏦 <b>" + sc("wallet information") + "</b>\n\n<blockquote>👛 <b>" + sc("method") + ":</b> Nagad\n💵 <b>" + sc("your number") + ":</b> {number}\n⚙️ <b>" + sc("status") + ":</b> {status}</blockquote>",
    "wallet_ask": "💳 <b>" + sc("set wallet") + "</b>\n\n<blockquote>📱 আপনার <b>নগদ নাম্বার</b> লিখে পাঠান।</blockquote>\n<blockquote>💡 ১১ ডিজিটের সঠিক নাম্বার দিন (যেমন 01XXXXXXXXX)।</blockquote>\n✍️ নিচে নাম্বার লিখুন 👇",
    "wallet_bad": "❌ <b>ভুল নাম্বার!</b>\nশুধু ১১ ডিজিটের নগদ নাম্বার দিন (01 দিয়ে শুরু)।",
    "wallet_ok": "✅ <b>" + sc("wallet set successful") + "</b>\n\n<blockquote>💳 <b>" + sc("nagad wallet") + ":</b> {number}\n🎉 আপনার Wallet সফলভাবে সেট করা হয়েছে।\n📤 এখন আপনি Withdraw করতে পারবেন।</blockquote>",
    "wd_nowallet": "⚠️ <b>আগে Nagad Wallet সেট করুন!</b>\n<blockquote>নিচের বাটন চেপে আপনার নগদ নাম্বার সেট করুন।</blockquote>",
    "wd_ask": "💥 <b>" + sc("withdraw") + "</b>\n\n<blockquote>📱 <b>" + sc("nagad number") + ":</b> {number}\n💰 <b>" + sc("balance") + ":</b> {balance}\n⬇️ <b>" + sc("minimum") + ":</b> {min}</blockquote>\n✍️ <b>কত টাকা তুলতে চান? অ্যামাউন্ট লিখুন 👇</b>\n<i>নাম্বার বদলাতে নিচে Change চাপুন।</i>",
    "wd_low": "❌ <b>সর্বনিম্ন Withdraw {min}</b>",
    "wd_nobal": "❌ <b>আপনার ব্যালেন্স যথেষ্ট নয়!</b>\n💰 Balance: {balance}",
    "wd_bad": "❌ সঠিক অ্যামাউন্ট (সংখ্যা) লিখুন।",
    "wd_ok": "✅ <b>" + sc("withdraw request sent") + "</b>\n\n<blockquote>💸 <b>" + sc("amount") + ":</b> {amount}\n📱 <b>" + sc("number") + ":</b> {number}\n⏳ <b>" + sc("status") + ":</b> Pending</blockquote>\nঅ্যাডমিন ভেরিফাই করে পেমেন্ট পাঠিয়ে দেবে।",
    "wd_paid": "✅ <b>" + sc("withdraw approved") + "</b>\n\n<blockquote>💸 <b>" + sc("amount") + ":</b> {amount}\n📱 <b>" + sc("number") + ":</b> {number}\n✅ <b>" + sc("status") + ":</b> Approved</blockquote>\n🎉 আপনার পেমেন্ট পাঠানো হয়েছে!",
    "wd_rejected": "❌ <b>" + sc("withdraw rejected") + "</b>\n\n<blockquote>💸 <b>" + sc("amount") + ":</b> {amount} আপনার ব্যালেন্সে ফেরত দেওয়া হয়েছে।</blockquote>",
    "bonus_ok": "🎁 <b>" + sc("daily bonus") + "</b>\n\n<blockquote>🎉 অভিনন্দন! আপনি <b>{amount}</b> বোনাস পেয়েছেন।\n⏳ পরবর্তী বোনাস: {time} পর</blockquote>",
    "bonus_wait": "⏳ <b>" + sc("daily bonus") + "</b>\n\n<blockquote>🎁 <b>" + sc("bonus") + ":</b> Already Claimed ❌\n⏳ <b>" + sc("next bonus") + ":</b> {time}\n➡️ <b>" + sc("can claim") + ":</b> After {hours} Hours</blockquote>",
    "gift_ask": "🎀 <b>" + sc("gift code") + "</b>\n\n<blockquote>🎟 আপনার Gift Code টি এখানে পাঠান:</blockquote>\n<blockquote>💡 সঠিক Gift Code পাঠালে আপনার Balance-এ যোগ হবে।</blockquote>\n❌ বাতিল করতে নিচের Cancel বাটনে চাপুন।",
    "gift_ok": "🎉 <b>" + sc("gift code redeemed") + "</b>\n\n<blockquote>💰 আপনি <b>{amount}</b> পেয়েছেন!</blockquote>",
    "gift_bad": "❌ <b>কোডটি ভুল অথবা মেয়াদ শেষ।</b>",
    "gift_used": "⚠️ <b>আপনি এই কোড আগেই ব্যবহার করেছেন।</b>",
    "leaderboard": "🏆 <b>" + sc("top referrers") + "</b>\n\n{rows}",
    "stats": "📊 <b>" + sc("bot statistics") + "</b>\n\n<blockquote>👥 <b>" + sc("total users") + ":</b> {users}\n💸 <b>" + sc("total paid") + ":</b> {paid}\n📤 <b>" + sc("withdrawals") + ":</b> {wds}</blockquote>",
    "creator": "🤖 <b>" + sc("bot creator") + "</b>\n\n<blockquote>👨‍💻 এই বটটি তৈরি করেছেন: <b>Admin</b></blockquote>",
    # পেমেন্ট চ্যানেলের পোস্ট (অ্যাডমিন Approve করার পরে যায়)
    "pay_post": "✅ <b>" + sc("withdraw approved") + "</b>\n\n<blockquote>🆔 <b>" + sc("user id") + ":</b> <code>{masked}</code>\n💰 <b>" + sc("amount") + ":</b> {amount}\n📱 <b>" + sc("number") + ":</b> 🔒 " + sc("hidden") + "\n👥 <b>" + sc("total referrals") + ":</b> {refs}\n✅ <b>" + sc("status") + ":</b> Approved</blockquote>",
}
TEXT_LABELS = {
    "captcha_ask": "Captcha", "captcha_wrong": "Captcha wrong", "banned": "Banned", "join": "Join screen", "join_fail": "Join fail",
    "home": "Home", "profile": "Profile", "referral": "Referral", "new_ref": "New referral",
    "wallet_info": "Wallet info", "wallet_ask": "Wallet ask", "wallet_ok": "Wallet ok",
    "wd_ask": "Withdraw ask", "wd_ok": "Withdraw sent", "wd_paid": "Paid", "wd_rejected": "Rejected",
    "bonus_ok": "Bonus ok", "bonus_wait": "Bonus wait", "gift_ask": "Gift ask", "gift_ok": "Gift ok",
    "leaderboard": "Leaderboard", "stats": "Statistics", "creator": "Bot Creator",
    "pay_post": "Payment channel post", "captcha_ok": "Captcha ok", "wallet_bad": "Wrong number",
    "wd_nowallet": "No wallet", "wd_low": "Below minimum", "wd_nobal": "Low balance",
    "wd_bad": "Wrong amount", "gift_bad": "Wrong code", "gift_used": "Code used",
}
# প্রতিটি স্ক্রিনের জন্য আলাদা ছবি (Admin → Set Images)। আলাদা ছবি না দিলে PARENT এর ছবি দেখাবে।
IMAGE_LABELS = {
    "join": "Join Channels", "home": "Home", "profile": "Balance/Profile", "referral": "Referral",
    "newref": "New Referral Alert", "wallet": "Wallet", "wallet_ask": "Set Wallet", "wallet_ok": "Wallet Saved",
    "withdraw": "Withdraw", "wd_sent": "Withdraw Sent", "paid": "Payment Paid", "rejected": "Withdraw Rejected",
    "bonus": "Bonus", "bonus_ok": "Bonus Claimed", "gift": "Gift Code", "gift_ok": "Gift Redeemed",
    "leaderboard": "Leaderboard", "stats": "Statistics", "creator": "Bot Creator",
    "banned": "Banned", "admin": "Admin Panel",
}
IMAGE_KEYS = list(IMAGE_LABELS)
IMAGE_PARENT = {"wallet_ask": "wallet", "wallet_ok": "wallet", "wd_sent": "withdraw", "bonus_ok": "bonus", "gift_ok": "gift"}


# ───────────────────────── CAPTCHA IMAGE ─────────────────────────
def captcha_image(code):
    W, H = 300, 120
    img = Image.new("RGB", (W, H), (88, 100, 180))
    d = ImageDraw.Draw(img)
    for _ in range(2500):
        d.point((random.randrange(W), random.randrange(H)), fill=tuple(random.randint(60, 200) for _ in range(3)))
    font = None
    for path in ("DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(path, 70)
            break
        except Exception:
            pass
    if font is None:
        try:
            font = ImageFont.load_default(size=70)
        except TypeError:
            font = ImageFont.load_default()
    x = 22
    for ch in code:
        tile = Image.new("RGBA", (80, 100), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((8, 4), ch, font=font, fill=(238, 238, 252, 255))
        tile = tile.rotate(random.randint(-25, 25), expand=1, resample=Image.BICUBIC)
        img.paste(tile, (x, random.randint(0, 14)), tile)
        x += 64
    for _ in range(5):
        d.line([(random.randrange(W), random.randrange(H)), (random.randrange(W), random.randrange(H))], fill=(255, 255, 255), width=2)
    img = img.filter(ImageFilter.SMOOTH)
    bio = io.BytesIO()
    img.save(bio, "PNG")
    bio.seek(0)
    bio.name = "captcha.png"
    return bio


# ───────────────────────── BOT FACTORY ─────────────────────────
def build(token, admins, label="main"):
    bot = telebot.TeleBot(token, parse_mode="HTML", threaded=True, num_threads=12)
    try:
        bot.remove_webhook()
    except Exception:
        pass
    me = bot.get_me()
    bid = me.id
    db = mongo["bot_%d" % bid]
    admins = set(admins)
    states = {}
    warned = set()
    BOTS[bid] = {"db": db}

    # ---------- config ----------
    def cfg():
        d = db.settings.find_one({"_id": "cfg"}) or {}
        out = dict(DEFAULTS)
        out.update({k: v for k, v in d.items() if k not in ("_id", "texts", "images")})
        out["texts"] = d.get("texts", {})
        out["images"] = d.get("images", {})
        return out

    def setc(k, v):
        db.settings.update_one({"_id": "cfg"}, {"$set": {k: v}}, upsert=True)

    def T(key, **kw):
        tpl = cfg()["texts"].get(key) or TEXTS[key]
        try:
            return tpl.format_map(Safe(kw))
        except Exception:
            return tpl

    def cid(v):
        v = str(v).strip()
        return int(v) if re.fullmatch(r"-?\d+", v) else v

    def U(uid):
        return db.users.find_one({"_id": uid})

    def is_admin(uid):
        return uid in admins

    def ref_link(uid):
        return "https://t.me/%s?start=%d" % (me.username, uid)

    # ---------- send helpers ----------
    def send_screen(chat, key, text, kb=None, effect=False):
        imgs = cfg()["images"]
        img = imgs.get(key) or imgs.get(IMAGE_PARENT.get(key, ""))
        kw = {"message_effect_id": EFFECT_CONFETTI} if effect else {}
        try:
            if img and len(text) <= 1000:
                return bot.send_photo(chat, img, caption=text, reply_markup=kb, **kw)
            if img:
                bot.send_photo(chat, img)
            return bot.send_message(chat, text, reply_markup=kb, **kw)
        except Exception as e:
            log.warning("send_screen fallback: %s", e)
            try:
                return bot.send_message(chat, text, reply_markup=kb)
            except Exception as e2:
                log.warning("send failed: %s", e2)

    def loading(chat, stages=None):
        """প্রতিটি ধাপ আলাদা করে 100% হয়, তারপর পরের ধাপ। একটাই মেসেজ এডিট হয়।"""
        if isinstance(stages, str):
            stages = (stages,)
        stages = tuple(stages or LOAD_DEFAULT)
        msg = None
        try:
            for si, label in enumerate(stages):
                for p in (35, 70, 100):
                    icon = "✅" if p == 100 else SPIN[p % 4]
                    txt = "%s <b>%s…</b>\n<code>%s %d%%</code>" % (icon, esc(label), pbar(p), p)
                    if msg is None:
                        msg = bot.send_message(chat, txt)
                    else:
                        bot.edit_message_text(txt, chat, msg.message_id)
                    time.sleep(0.3)
        except Exception as e:
            log.warning("loading: %s", e)
        if msg is not None:
            try:
                bot.delete_message(chat, msg.message_id)
            except Exception:
                pass

    def menu_kb(uid):
        B = types.InlineKeyboardButton
        kb = types.InlineKeyboardMarkup(row_width=2)
        for row in MENU_ROWS:
            kb.row(*[B(BTN[x], callback_data="m:" + x) for x in row])
        if is_admin(uid):
            kb.row(B(BTN["adm"], callback_data="m:adm"))
        return kb

    def back_kb(k=None):
        k = k or types.InlineKeyboardMarkup()
        k.row(types.InlineKeyboardButton("🏠 " + sc("menu"), callback_data="home"))
        return k

    def drop_old_keyboard(uid, chat):
        """আগের নিচের কিবোর্ড একবার সরিয়ে দেয়"""
        if (U(uid) or {}).get("kb_removed"):
            return
        try:
            x = bot.send_message(chat, "⏳", reply_markup=types.ReplyKeyboardRemove())
            bot.delete_message(chat, x.message_id)
            db.users.update_one({"_id": uid}, {"$set": {"kb_removed": True}})
        except Exception as e:
            log.warning("keyboard remove: %s", e)

    def send_home(uid, chat, effect=False):
        drop_old_keyboard(uid, chat)
        u = U(uid) or {}
        txt = T("home", balance=money(u.get("balance", 0)), name=esc(u.get("name")), id=uid)
        send_screen(chat, "home", txt, menu_kb(uid), effect)

    def cancel_kb():
        k = types.InlineKeyboardMarkup()
        k.add(types.InlineKeyboardButton("❌ Cancel", callback_data="cancel"))
        return k

    # ---------- gate ----------
    def joined(uid, ch):
        try:
            cm = bot.get_chat_member(ch["_id"], uid)
            if cm.status in ("member", "administrator", "creator"):
                return True
            if cm.status == "restricted" and getattr(cm, "is_member", False):
                return True
            return False
        except Exception as e:
            s = str(e)
            log.warning("join check %s: %s", ch["_id"], s)
            setup = ("chat not found", "not enough rights", "member list is inaccessible", "bot is not a member")
            if any(x in s for x in setup) and ch["_id"] not in warned:
                warned.add(ch["_id"])
                for a in admins:
                    try:
                        bot.send_message(a, "⚠️ <b>Channel Error</b>\n<b>%s</b>\nবটকে ওই চ্যানেলে <b>Admin</b> বানান অথবা চ্যানেলটি Remove করুন। ঠিক না করা পর্যন্ত ইউজাররা বট ব্যবহার করতে পারবে না।\n<code>%s</code>" % (esc(ch.get("title")), esc(s[:200])))
                    except Exception:
                        pass
            return False

    def missing_channels(uid):
        return [c for c in db.channels.find() if not joined(uid, c)]

    def send_captcha(uid, chat):
        code = "".join(random.choice("0123456789") for _ in range(4))
        db.users.update_one({"_id": uid}, {"$set": {"captcha": code}})
        try:
            bot.send_photo(chat, captcha_image(code), caption=T("captcha_ask"))
        except Exception as e:
            log.warning("captcha send: %s", e)

    def send_join(chat, miss):
        k = types.InlineKeyboardMarkup(row_width=2)
        btns = [types.InlineKeyboardButton(sc("channel") + "🧬", url=c["link"]) for c in miss]
        k.add(*btns)
        k.row(types.InlineKeyboardButton("🏠 " + sc("menu"), callback_data="joined"))
        send_screen(chat, "join", T("join"), k)

    def activate(u):
        """first time a user completes everything -> pay referrer"""
        uid = u["_id"]
        r = db.users.find_one_and_update({"_id": uid, "active": {"$ne": True}}, {"$set": {"active": True}})
        if not r:
            return
        ref = r.get("ref")
        if ref and not r.get("ref_paid"):
            reward = cfg()["ref_reward"]
            ok = db.users.update_one({"_id": ref, "banned": {"$ne": True}}, {"$inc": {"balance": reward, "refs": 1}})
            if ok.modified_count:
                db.users.update_one({"_id": uid}, {"$set": {"ref_paid": True}})
                send_screen(ref, "newref", T("new_ref", reward=money(reward)), None, True)

    def gate(uid, chat):
        u = U(uid)
        if not u:
            bot.send_message(chat, "/start")
            return False
        if u.get("banned"):
            send_screen(chat, "banned", T("banned"))
            return False
        if is_admin(uid):
            return True
        c = cfg()
        if c["captcha_on"] and not u.get("captcha_ok"):
            send_captcha(uid, chat)
            return False
        miss = missing_channels(uid)
        if miss:
            send_join(chat, miss)
            return False
        activate(u)
        return True

    def proceed(uid, chat, effect=True):
        if gate(uid, chat):
            send_home(uid, chat, effect)

    # ---------- screens ----------
    def wallet_text(u):
        w = u.get("wallet")
        return T("wallet_info", number=esc(w) if w else "Not Set", status="Payment Account" if w else "Not Set")

    def screen_profile(uid, chat):
        u = U(uid)
        k = types.InlineKeyboardMarkup()
        k.add(types.InlineKeyboardButton("💥 " + sc("withdraw"), callback_data="m:wd"), types.InlineKeyboardButton("👛 " + sc("wallet"), callback_data="m:wal"))
        send_screen(chat, "profile", T("profile", name=esc(u.get("name")), id=uid, balance=money(u.get("balance", 0)), refs=u.get("refs", 0), wallet=esc(u.get("wallet")) or "Not Set"), back_kb(k), True)

    def screen_ref(uid, chat):
        u = U(uid)
        link = ref_link(uid)
        k = types.InlineKeyboardMarkup()
        k.add(types.InlineKeyboardButton("🤝 Share Referral", url="https://t.me/share/url?url=%s&text=%s" % (quote(link), quote("🎁 এই বটে জয়েন করে আয় করুন!"))))
        send_screen(chat, "referral", T("referral", name=esc(u.get("name")), refs=u.get("refs", 0), reward=money(cfg()["ref_reward"]), link=link), back_kb(k), True)

    def screen_wallet(uid, chat):
        u = U(uid)
        k = types.InlineKeyboardMarkup()
        k.add(types.InlineKeyboardButton("✏️ Change Wallet" if u.get("wallet") else "💳 Set Wallet", callback_data="setwallet"))
        send_screen(chat, "wallet", wallet_text(u), back_kb(k))

    def screen_withdraw(uid, chat):
        u = U(uid)
        c = cfg()
        if not u.get("wallet"):
            k = types.InlineKeyboardMarkup()
            k.add(types.InlineKeyboardButton("💳 Set Wallet", callback_data="setwallet"))
            send_screen(chat, "withdraw", T("wd_nowallet"), back_kb(k))
            return
        states[uid] = {"a": "wd_amount"}
        k = types.InlineKeyboardMarkup()
        k.add(types.InlineKeyboardButton("✏️ Change", callback_data="setwallet"), types.InlineKeyboardButton("❌ Cancel", callback_data="cancel"))
        send_screen(chat, "withdraw", T("wd_ask", number=esc(u["wallet"]), balance=money(u.get("balance", 0)), min=money(c["min_withdraw"])), k)

    def screen_bonus(uid, chat):
        c = cfg()
        period = float(c["bonus_hours"]) * 3600
        u = U(uid)
        now = time.time()
        last = u.get("last_bonus", 0)
        if now - last >= period:
            r = db.users.find_one_and_update({"_id": uid, "$or": [{"last_bonus": {"$exists": False}}, {"last_bonus": {"$lte": now - period}}]},
                                             {"$set": {"last_bonus": now}, "$inc": {"balance": c["bonus_amount"]}})
            if r:
                send_screen(chat, "bonus_ok", T("bonus_ok", amount=money(c["bonus_amount"]), time=fmt_time(period), hours=num(c["bonus_hours"])), back_kb(), True)
                return
        send_screen(chat, "bonus", T("bonus_wait", time=fmt_time(period - (now - last)), hours=num(c["bonus_hours"])), back_kb())

    def screen_gift(uid, chat):
        states[uid] = {"a": "gift"}
        send_screen(chat, "gift", T("gift_ask"), cancel_kb())

    def screen_lead(uid, chat):
        top = list(db.users.find({"refs": {"$gt": 0}}).sort("refs", -1).limit(10))
        medals = ["🥇", "🥈", "🥉"] + ["🏅"] * 7
        rows = "\n".join("%s <code>%s</code> — <b>%d</b> 👥" % (medals[i], x["_id"], x.get("refs", 0)) for i, x in enumerate(top)) or "<i>এখনো কেউ রেফার করেনি।</i>"
        send_screen(chat, "leaderboard", T("leaderboard", rows="<blockquote>%s</blockquote>" % rows if top else rows), back_kb())

    def screen_stats(uid, chat):
        paid = sum(x["amount"] for x in db.withdraws.find({"status": "paid"}))
        send_screen(chat, "stats", T("stats", users=db.users.count_documents({}), paid=money(paid), wds=db.withdraws.count_documents({"status": "paid"})), back_kb())

    def screen_creator(uid, chat):
        send_screen(chat, "creator", T("creator"), back_kb())

    MENU = {
        "bal": screen_profile, "ref": screen_ref, "wal": screen_wallet, "wd": screen_withdraw,
        "bon": screen_bonus, "gift": screen_gift, "lead": screen_lead, "stat": screen_stats, "crt": screen_creator,
    }

    def open_option(uid, chat, key):
        """প্রতিবার আগে চ্যানেল চেক, তারপর লোডিং, তারপর স্ক্রিন"""
        states.pop(uid, None)
        if key == "adm":
            if is_admin(uid):
                send_admin(chat)
        elif key in MENU and gate(uid, chat):
            loading(chat, OPTION_LOADING[key])
            MENU[key](uid, chat)

    # ---------- withdraw ----------
    def do_withdraw(m, u, amt):
        uid = m.from_user.id
        c = cfg()
        if amt < c["min_withdraw"]:
            bot.send_message(m.chat.id, T("wd_low", min=money(c["min_withdraw"])))
            return
        r = db.users.find_one_and_update({"_id": uid, "balance": {"$gte": amt}}, {"$inc": {"balance": -amt}})
        if not r:
            bot.send_message(m.chat.id, T("wd_nobal", balance=money(u.get("balance", 0))))
            return
        states.pop(uid, None)
        wid = db.withdraws.insert_one({"uid": uid, "amount": amt, "number": u["wallet"], "status": "pending", "ts": time.time()}).inserted_id
        loading(m.chat.id, ("Processing", "Verifying Balance", "Sending Request"))
        send_screen(m.chat.id, "wd_sent", T("wd_ok", amount=money(amt), number=esc(u["wallet"])), back_kb(), True)
        ptxt = ("📥 <b>NEW WITHDRAW REQUEST</b>\n\n<blockquote>👤 <b>Name:</b> %s\n🆔 <b>User ID:</b> <code>%s</code>\n💸 <b>Amount:</b> %s\n"
                "📱 <b>Nagad:</b> <code>%s</code>\n👥 <b>Referrals:</b> %s</blockquote>\n⏳ <b>Status:</b> Pending") % (
            esc(u.get("name")), uid, money(amt), esc(u["wallet"]), u.get("refs", 0))
        k = types.InlineKeyboardMarkup()
        k.add(types.InlineKeyboardButton("✅ Approve", callback_data="wd:ok:%s" % wid), types.InlineKeyboardButton("❌ Reject", callback_data="wd:no:%s" % wid))
        targets = [cid(c["priv_ch"])] if c["priv_ch"] else list(admins)
        for t in targets:
            try:
                bot.send_message(t, ptxt, reply_markup=k)
            except Exception as e:
                log.warning("priv send: %s", e)

    def mask_id(uid):
        x = str(uid)
        return x[:4] + "•" * max(3, len(x) - 4)

    def post_payment(w):
        """অ্যাডমিন Approve করার পরে পেমেন্ট চ্যানেলে পোস্ট"""
        pub = cfg()["pub_ch"]
        if not pub:
            return
        u = U(w["uid"]) or {}
        k = types.InlineKeyboardMarkup()
        k.add(types.InlineKeyboardButton("🤖 " + sc("our bot"), url="https://t.me/%s?start" % me.username))
        bot.send_message(cid(pub), T("pay_post", masked=mask_id(w["uid"]), amount=money(w["amount"]), refs=u.get("refs", 0)), reply_markup=k)

    # ---------- admin panel ----------
    def admin_kb():
        k = types.InlineKeyboardMarkup(row_width=2)
        B = types.InlineKeyboardButton
        k.add(B("📊 Stats", callback_data="ad:stats"), B("📢 Broadcast", callback_data="ad:bc"))
        k.add(B("👤 User Info", callback_data="ad:info"), B("✉️ Message User", callback_data="ad:pm"))
        k.add(B("➕ Add Balance", callback_data="ad:badd"), B("➖ Deduct Balance", callback_data="ad:bsub"))
        k.add(B("🚫 Ban", callback_data="ad:ban"), B("✅ Unban", callback_data="ad:unban"))
        k.add(B("📡 Channels", callback_data="ad:ch"), B("⚙️ Settings", callback_data="ad:set"))
        k.add(B("📝 Edit Texts", callback_data="ad:txt"), B("🖼 Set Images", callback_data="ad:img"))
        k.add(B("🎟 Gift Code", callback_data="ad:gift"), B("🤖 Clone Bot", callback_data="ad:clone"))
        return k

    def send_admin(chat):
        send_screen(chat, "admin", "⚙️ <b>" + sc("admin panel") + "</b>\n<blockquote>সবকিছু এখান থেকে কন্ট্রোল করুন 👇</blockquote>", admin_kb())

    def ask(uid, chat, action, prompt, **extra):
        states[uid] = dict(a=action, **extra)
        bot.send_message(chat, prompt + "\n\n<i>বাতিল: /cancel</i>")

    def channels_view(chat, mid=None):
        k = types.InlineKeyboardMarkup()
        lines = []
        for i, c in enumerate(db.channels.find(), 1):
            lines.append("%s <b>%s</b>\n<code>%s</code>" % (circled(i), esc(c.get("title")), c["_id"]))
            k.add(types.InlineKeyboardButton("🗑 Remove %s %s" % (circled(i), (c.get("title") or "")[:20]), callback_data="chdel:%s" % c["_id"]))
        k.add(types.InlineKeyboardButton("➕ Add Channel", callback_data="ad:chadd"))
        k.add(types.InlineKeyboardButton("⬅️ Back", callback_data="ad:home"))
        txt = "📡 <b>" + sc("force join channels") + "</b>\n\n" + ("\n\n".join(lines) if lines else "<i>কোনো চ্যানেল নেই</i>")
        bot.send_message(chat, txt, reply_markup=k)

    def settings_view(chat):
        c = cfg()
        k = types.InlineKeyboardMarkup(row_width=2)
        B = types.InlineKeyboardButton
        k.add(B("💰 Referral Reward", callback_data="set:ref_reward"), B("⬇️ Min Withdraw", callback_data="set:min_withdraw"))
        k.add(B("🎁 Bonus Amount", callback_data="set:bonus_amount"), B("⏳ Bonus Hours", callback_data="set:bonus_hours"))
        k.add(B("🔒 Private Channel", callback_data="set:priv_ch"), B("📢 Public Channel", callback_data="set:pub_ch"))
        k.add(B("%s Captcha" % ("🟢" if c["captcha_on"] else "🔴"), callback_data="tg:captcha_on"))
        k.add(B("⬅️ Back", callback_data="ad:home"))
        txt = ("⚙️ <b>" + sc("settings") + "</b>\n\n<blockquote>💰 Referral Reward: <b>%s</b>\n⬇️ Min Withdraw: <b>%s</b>\n🎁 Bonus: <b>%s</b> / <b>%s</b>h\n"
               "🔒 Private Channel: <code>%s</code>\n📢 Public Channel: <code>%s</code></blockquote>") % (
            money(c["ref_reward"]), money(c["min_withdraw"]), money(c["bonus_amount"]), num(c["bonus_hours"]), esc(c["priv_ch"]) or "—", esc(c["pub_ch"]) or "—")
        bot.send_message(chat, txt, reply_markup=k)

    def user_card(x):
        return ("👤 <b>%s</b>\n<blockquote>🆔 <code>%s</code>\n💰 Balance: %s\n👥 Referrals: %s\n📱 Wallet: %s\n"
                "🚫 Banned: %s\n✅ Active: %s</blockquote>") % (
            esc(x.get("name")), x["_id"], money(x.get("balance", 0)), x.get("refs", 0), esc(x.get("wallet")) or "—",
            bool(x.get("banned")), bool(x.get("active")))

    def admin_state(m, st):
        uid, chat = m.from_user.id, m.chat.id
        a = st["a"]
        text = (m.text or "").strip()
        states.pop(uid, None)

        def need_user():
            if not text.isdigit() or not U(int(text)):
                bot.send_message(chat, "❌ User পাওয়া যায়নি।")
                return None
            return int(text)

        if a == "bc":
            users = [x["_id"] for x in db.users.find({}, {"_id": 1})]
            bot.send_message(chat, "📢 Broadcast শুরু… (%d users)" % len(users))

            def run():
                ok = 0
                for t in users:
                    try:
                        bot.copy_message(t, chat, m.message_id)
                        ok += 1
                    except Exception:
                        pass
                    time.sleep(0.05)
                bot.send_message(chat, "✅ Broadcast done: %d/%d" % (ok, len(users)))
            threading.Thread(target=run, daemon=True).start()
        elif a == "pm_id":
            t = need_user()
            if t:
                states[uid] = {"a": "pm_msg", "t": t}
                bot.send_message(chat, "✉️ এখন মেসেজ পাঠান (টেক্সট/ছবি/যেকোনো কিছু)।")
        elif a == "pm_msg":
            try:
                bot.copy_message(st["t"], chat, m.message_id)
                bot.send_message(chat, "✅ পাঠানো হয়েছে।")
            except Exception as e:
                bot.send_message(chat, "❌ %s" % esc(str(e)[:150]))
        elif a in ("badd", "bsub"):
            p = text.split()
            try:
                t, amt = int(p[0]), float(p[1])
                assert U(t)
            except Exception:
                bot.send_message(chat, "❌ ফরম্যাট: <code>USERID AMOUNT</code>")
                return
            amt = abs(amt) if a == "badd" else -abs(amt)
            db.users.update_one({"_id": t}, {"$inc": {"balance": amt}})
            bot.send_message(chat, "✅ Done. New balance: %s" % money(U(t)["balance"]))
            try:
                bot.send_message(t, ("💰 <b>Balance Added:</b> %s" if amt > 0 else "💸 <b>Balance Deducted:</b> %s") % money(abs(amt)))
            except Exception:
                pass
        elif a in ("ban", "unban", "info"):
            t = need_user()
            if not t:
                return
            if a == "ban":
                db.users.update_one({"_id": t}, {"$set": {"banned": True}})
                bot.send_message(chat, "🚫 Banned %d" % t)
            elif a == "unban":
                db.users.update_one({"_id": t}, {"$set": {"banned": False}})
                bot.send_message(chat, "✅ Unbanned %d" % t)
            else:
                bot.send_message(chat, user_card(U(t)))
        elif a == "chadd":
            p = text.split()
            if not p:
                return
            target = cid(p[0] if (p[0].startswith("@") or re.fullmatch(r"-?\d+", p[0])) else "@" + p[0])
            try:
                ch = bot.get_chat(target)
                cm = bot.get_chat_member(ch.id, bid)
                if cm.status not in ("administrator", "creator"):
                    bot.send_message(chat, "❌ আগে বটকে ওই চ্যানেলে <b>Admin</b> বানান, তারপর আবার দিন।")
                    return
                link = p[1] if len(p) > 1 else ("https://t.me/%s" % ch.username if ch.username else (ch.invite_link or bot.export_chat_invite_link(ch.id)))
                db.channels.update_one({"_id": ch.id}, {"$set": {"title": ch.title, "link": link}}, upsert=True)
                warned.discard(ch.id)
                bot.send_message(chat, "✅ Channel added: <b>%s</b>" % esc(ch.title))
            except Exception as e:
                bot.send_message(chat, "❌ চ্যানেল পাওয়া যায়নি (chat not found)।\nবটকে চ্যানেলে Admin বানিয়েছেন তো?\n<code>%s</code>" % esc(str(e)[:150]))
        elif a == "set":
            k = st["k"]
            if k in ("priv_ch", "pub_ch"):
                setc(k, "" if text == "0" else text)
            else:
                try:
                    setc(k, float(text))
                except Exception:
                    bot.send_message(chat, "❌ শুধু সংখ্যা দিন।")
                    return
            bot.send_message(chat, "✅ Saved.")
            settings_view(chat)
        elif a == "txt":
            k = st["k"]
            if not m.text:
                bot.send_message(chat, "❌ শুধু লেখা (টেক্সট) পাঠান।")
                return
            if text.lower() == "reset":
                db.settings.update_one({"_id": "cfg"}, {"$unset": {"texts.%s" % k: ""}}, upsert=True)
            else:
                db.settings.update_one({"_id": "cfg"}, {"$set": {"texts.%s" % k: m.html_text}}, upsert=True)
            bot.send_message(chat, "✅ Text saved.")
        elif a == "img":
            k = st["k"]
            if m.photo:
                db.settings.update_one({"_id": "cfg"}, {"$set": {"images.%s" % k: m.photo[-1].file_id}}, upsert=True)
                bot.send_message(chat, "✅ Image saved for <b>%s</b>." % k)
            elif text.lower() == "remove":
                db.settings.update_one({"_id": "cfg"}, {"$unset": {"images.%s" % k: ""}}, upsert=True)
                bot.send_message(chat, "🗑 Image removed.")
            else:
                bot.send_message(chat, "❌ ছবি পাঠান অথবা <code>remove</code> লিখুন।")
        elif a == "gift_new":
            p = text.split()
            try:
                code, amt, uses = p[0].upper(), float(p[1]), int(p[2])
            except Exception:
                bot.send_message(chat, "❌ ফরম্যাট: <code>CODE AMOUNT USES</code>\nযেমন: <code>EID2026 5 100</code>")
                return
            db.gifts.update_one({"_id": code}, {"$set": {"amount": amt, "left": uses, "used_by": []}}, upsert=True)
            bot.send_message(chat, "✅ Gift code <code>%s</code> = %s × %d" % (code, money(amt), uses))
        elif a == "clone":
            tk = text.strip()
            if not re.fullmatch(r"\d+:[\w-]{30,}", tk):
                bot.send_message(chat, "❌ এটা সঠিক Bot Token নয়।")
                return
            try:
                uname = clone_bot(tk, uid)
                bot.send_message(chat, "✅ <b>Clone তৈরি!</b>\n@%s চালু হয়েছে।\nওই বটে /start দিয়ে আপনি Admin Panel পাবেন (/admin)। ইউজার ডাটা ফাঁকা থাকবে।" % uname)
            except Exception as e:
                bot.send_message(chat, "❌ Clone failed: <code>%s</code>" % esc(str(e)[:200]))

    # ───────────── handlers ─────────────
    @bot.message_handler(commands=["start"], chat_types=["private"])
    def on_start(m):
        uid = m.from_user.id
        states.pop(uid, None)
        parts = (m.text or "").split(maxsplit=1)
        ref = int(parts[1]) if len(parts) > 1 and parts[1].strip().isdigit() else None
        name = m.from_user.first_name or "User"
        u = U(uid)
        if not u:
            if ref == uid or (ref and not U(ref)):
                ref = None
            db.users.insert_one({"_id": uid, "name": name, "username": m.from_user.username, "balance": 0.0, "refs": 0,
                                 "ref": ref, "joined": time.time(), "captcha_ok": False})
        else:
            db.users.update_one({"_id": uid}, {"$set": {"name": name, "username": m.from_user.username}})
        loading(m.chat.id)
        proceed(uid, m.chat.id)

    @bot.message_handler(commands=["id", "myid"], chat_types=["private"])
    def on_id(m):
        uid = m.from_user.id
        bot.send_message(m.chat.id, "🆔 <b>Your Telegram ID:</b> <code>%d</code>\n👑 <b>Admin:</b> %s" % (uid, "✅ Yes" if is_admin(uid) else "❌ No"))

    @bot.message_handler(commands=["admin"], chat_types=["private"])
    def on_admin(m):
        uid = m.from_user.id
        if is_admin(uid):
            states.pop(uid, None)
            return send_admin(m.chat.id)
        bot.send_message(m.chat.id, "⛔ <b>আপনি এই বটের অ্যাডমিন নন।</b>\n<blockquote>🆔 আপনার ID: <code>%d</code>\nRender → Environment → <b>ADMIN_IDS</b> এ ঠিক এই নাম্বারটি (শুধু সংখ্যা) দিন, তারপর Redeploy করুন।</blockquote>" % uid)

    @bot.message_handler(commands=["cancel"], chat_types=["private"])
    def on_cancel(m):
        states.pop(m.from_user.id, None)
        bot.send_message(m.chat.id, "❌ বাতিল করা হয়েছে।")

    @bot.message_handler(content_types=["text", "photo", "video", "document", "animation", "audio", "voice", "sticker"], chat_types=["private"])
    def router(m):
        uid, chat = m.from_user.id, m.chat.id
        text = (m.text or "").strip()
        u = U(uid)
        if not u:
            return on_start(m)
        if u.get("banned"):
            return send_screen(chat, "banned", T("banned"))
        c = cfg()
        # captcha answer
        if not is_admin(uid) and c["captcha_on"] and not u.get("captcha_ok"):
            if text and text == u.get("captcha"):
                db.users.update_one({"_id": uid}, {"$set": {"captcha_ok": True}})
                loading(chat, CAPTCHA_STAGES)
                bot.send_message(chat, T("captcha_ok"))
                return proceed(uid, chat)
            bot.send_message(chat, T("captcha_wrong"))
            return send_captcha(uid, chat)
        # menu buttons
        if text in LEGACY_BTN:
            text = BTN[LEGACY_BTN[text]]
        keys = {v: k for k, v in BTN.items()}
        key = LEGACY_BTN.get(text) or keys.get(text)
        if key:
            return open_option(uid, chat, key)
        st = states.get(uid)
        if not st:
            return
        a = st["a"]
        if is_admin(uid) and a not in ("wallet", "wd_amount", "gift"):
            return admin_state(m, st)
        if not gate(uid, chat):
            return
        if a == "wallet":
            if not re.fullmatch(r"01[3-9]\d{8}", text):
                return bot.send_message(chat, T("wallet_bad"))
            db.users.update_one({"_id": uid}, {"$set": {"wallet": text}})
            states.pop(uid, None)
            loading(chat, ("Validating Number", "Verifying", "Saving Wallet"))
            send_screen(chat, "wallet_ok", T("wallet_ok", number=esc(text)), back_kb(), True)
        elif a == "wd_amount":
            try:
                amt = float(text)
                assert amt > 0 and amt == amt
            except Exception:
                return bot.send_message(chat, T("wd_bad"))
            do_withdraw(m, U(uid), round(amt, 2))
        elif a == "gift":
            code = text.upper()
            g = db.gifts.find_one({"_id": code})
            if not g or g.get("left", 0) <= 0:
                return bot.send_message(chat, T("gift_bad"))
            if uid in g.get("used_by", []):
                return bot.send_message(chat, T("gift_used"))
            r = db.gifts.update_one({"_id": code, "left": {"$gt": 0}, "used_by": {"$ne": uid}}, {"$inc": {"left": -1}, "$push": {"used_by": uid}})
            if not r.modified_count:
                return bot.send_message(chat, T("gift_bad"))
            db.users.update_one({"_id": uid}, {"$inc": {"balance": g["amount"]}})
            states.pop(uid, None)
            loading(chat, ("Checking Code", "Verifying", "Redeeming"))
            send_screen(chat, "gift_ok", T("gift_ok", amount=money(g["amount"])), back_kb(), True)

    @bot.callback_query_handler(func=lambda c: True)
    def on_cb(c):
        uid, chat, d = c.from_user.id, c.message.chat.id, c.data or ""
        mid = c.message.message_id

        def ans(t=None, alert=False):
            try:
                bot.answer_callback_query(c.id, t, show_alert=alert)
            except Exception:
                pass

        def drop():
            try:
                bot.delete_message(chat, mid)
            except Exception:
                pass

        if d == "cancel":
            states.pop(uid, None)
            ans("Cancelled")
            return drop()
        if d == "joined":
            if not U(uid):
                return ans()
            if missing_channels(uid):
                return ans(re.sub(r"<[^>]+>", "", T("join_fail"))[:190], True)
            ans("✅")
            drop()
            loading(chat, ("Checking Channels", "Bot Opening"))
            return proceed(uid, chat)
        # user callbacks
        if d == "setwallet":
            if not gate(uid, chat):
                return ans()
            states[uid] = {"a": "wallet"}
            ans()
            return send_screen(chat, "wallet_ask", T("wallet_ask"), cancel_kb())
        if d.startswith("m:"):
            ans()
            return open_option(uid, chat, d[2:])
        if d == "go:wd":  # পুরোনো মেসেজের বাটন
            ans()
            return open_option(uid, chat, "wd")
        if d == "home":
            ans()
            states.pop(uid, None)
            return proceed(uid, chat, False)

        # withdraw approve/reject
        if d.startswith("wd:"):
            if not is_admin(uid) and str(chat) != str(cid(cfg()["priv_ch"] or 0)):
                return ans("Not allowed", True)
            _, act, wid = d.split(":")
            new = "paid" if act == "ok" else "rejected"
            w = db.withdraws.find_one_and_update({"_id": int(wid), "status": "pending"}, {"$set": {"status": new}})
            if not w:
                return ans("Already processed", True)
            ans("Done")
            tag = "✅ <b>APPROVED</b>" if act == "ok" else "❌ <b>REJECTED</b>"
            try:
                bot.edit_message_text(c.message.html_text.replace("Pending", "Approved" if act == "ok" else "Rejected") + "\n\n" + tag, chat, mid)
            except Exception:
                pass
            if act == "no":
                db.users.update_one({"_id": w["uid"]}, {"$inc": {"balance": w["amount"]}})
            if w.get("pub_mid"):  # আপডেটের আগের Pending পোস্ট মুছে ফেলা
                try:
                    bot.delete_message(w["pub_chat"], w["pub_mid"])
                except Exception:
                    pass
            if act == "ok":
                try:
                    post_payment(w)
                except Exception as e:
                    log.warning("pub send: %s", e)
                    for a in admins:
                        try:
                            bot.send_message(a, "⚠️ পেমেন্ট চ্যানেলে পোস্ট যায়নি। বটকে ওই চ্যানেলে Admin বানান।\n<code>%s</code>" % esc(str(e)[:150]))
                        except Exception:
                            pass
            try:
                send_screen(w["uid"], "paid" if act == "ok" else "rejected", T("wd_paid" if act == "ok" else "wd_rejected", amount=money(w["amount"]), number=esc(w["number"])))
            except Exception:
                pass
            return

        # ---- admin callbacks ----
        if not is_admin(uid):
            return ans()
        ans()
        if d == "ad:home":
            drop()
            return send_admin(chat)
        if d == "ad:stats":
            now = time.time()
            tot = db.users.count_documents({})
            txt = ("📊 <b>" + sc("admin stats") + "</b>\n<blockquote>👥 Users: <b>%d</b>\n✅ Active: <b>%d</b>\n🆕 Today: <b>%d</b>\n🚫 Banned: <b>%d</b>\n"
                   "💰 Total Balance: <b>%s</b>\n⏳ Pending Withdraw: <b>%d</b>\n💸 Total Paid: <b>%s</b></blockquote>") % (
                tot, db.users.count_documents({"active": True}), db.users.count_documents({"joined": {"$gte": now - 86400}}),
                db.users.count_documents({"banned": True}), money(sum(x.get("balance", 0) for x in db.users.find({}, {"balance": 1}))),
                db.withdraws.count_documents({"status": "pending"}), money(sum(x["amount"] for x in db.withdraws.find({"status": "paid"}))))
            return bot.send_message(chat, txt)
        simple = {
            "ad:bc": ("bc", "📢 <b>Broadcast</b>\nযে মেসেজ সবাইকে পাঠাতে চান সেটা পাঠান (টেক্সট/ছবি/ভিডিও)।"),
            "ad:pm": ("pm_id", "✉️ যাকে মেসেজ দেবেন তার <b>User ID</b> দিন:"),
            "ad:badd": ("badd", "➕ ফরম্যাট: <code>USERID AMOUNT</code>"),
            "ad:bsub": ("bsub", "➖ ফরম্যাট: <code>USERID AMOUNT</code>"),
            "ad:ban": ("ban", "🚫 Ban করতে <b>User ID</b> দিন:"),
            "ad:unban": ("unban", "✅ Unban করতে <b>User ID</b> দিন:"),
            "ad:info": ("info", "👤 <b>User ID</b> দিন:"),
            "ad:chadd": ("chadd", "📡 চ্যানেল যোগ করুন:\n<code>@username</code> অথবা <code>-100xxxxxxxxxx লিংক</code>\n\n(প্রাইভেট চ্যানেলে invite link দিন: <code>-1001234567890 https://t.me/+abc</code>)\n⚠️ বটকে আগে চ্যানেলে Admin বানান।"),
            "ad:gift": ("gift_new", "🎟 ফরম্যাট: <code>CODE AMOUNT USES</code>\nযেমন: <code>EID2026 5 100</code>"),
            "ad:clone": ("clone", "🤖 <b>Clone Bot</b>\n@BotFather থেকে নতুন বটের <b>API Token</b> পাঠান:"),
        }
        if d in simple:
            a, p = simple[d]
            return ask(uid, chat, a, p)
        if d == "ad:ch":
            return channels_view(chat)
        if d.startswith("chdel:"):
            db.channels.delete_one({"_id": int(d.split(":")[1])})
            drop()
            return channels_view(chat)
        if d == "ad:set":
            return settings_view(chat)
        if d.startswith("set:"):
            k = d.split(":")[1]
            hint = "চ্যানেল ID বা @username দিন (বন্ধ করতে 0)" if k in ("priv_ch", "pub_ch") else "নতুন মান (সংখ্যা) দিন"
            return ask(uid, chat, "set", "⚙️ <b>%s</b>\n%s" % (k, hint), k=k)
        if d.startswith("tg:"):
            k = d.split(":")[1]
            setc(k, not cfg()[k])
            drop()
            return settings_view(chat)
        if d == "ad:txt":
            k = types.InlineKeyboardMarkup(row_width=2)
            k.add(*[types.InlineKeyboardButton(v, callback_data="tx:%s" % key) for key, v in TEXT_LABELS.items()])
            k.add(types.InlineKeyboardButton("⬅️ Back", callback_data="ad:home"))
            return bot.send_message(chat, "📝 <b>কোন লেখা এডিট করবেন?</b>", reply_markup=k)
        if d.startswith("tx:"):
            key = d.split(":")[1]
            cur = cfg()["texts"].get(key) or TEXTS[key]
            ask(uid, chat, "txt", "📝 <b>%s</b>\n\nবর্তমান:\n<code>%s</code>\n\nনতুন লেখা পাঠান (HTML/ফরম্যাটিং চলবে)। ডিফল্টে ফেরাতে <code>reset</code> লিখুন।\n"
                "Placeholders: <code>{name} {id} {balance} {refs} {reward} {link} {min} {amount} {number} {time} {wallet} {hours} {masked}</code>" % (key, esc(cur)), k=key)
            return
        if d == "ad:img":
            k = types.InlineKeyboardMarkup(row_width=3)
            have = cfg()["images"]
            k.add(*[types.InlineKeyboardButton(("✅ " if have.get(x) else "▫️ ") + IMAGE_LABELS[x], callback_data="im:%s" % x) for x in IMAGE_KEYS])
            k.add(types.InlineKeyboardButton("⬅️ Back", callback_data="ad:home"))
            return bot.send_message(chat, "🖼 <b>কোন সেকশনে ছবি বসাবেন?</b>\n<i>✅ = ছবি দেওয়া আছে, ▫️ = নেই। আলাদা ছবি না দিলে মূল সেকশনের ছবি দেখাবে (যেমন Wallet Saved → Wallet)।</i>", reply_markup=k)
        if d.startswith("im:"):
            key = d.split(":")[1]
            return ask(uid, chat, "img", "🖼 <b>%s</b> সেকশনের জন্য ছবি পাঠান। (সরাতে <code>remove</code>)" % IMAGE_LABELS[key], k=key)

    # ---------- start polling ----------
    def poll():
        while True:
            try:
                bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
            except Exception as e:
                log.error("polling crashed (%s): %s", label, e)
                time.sleep(5)

    threading.Thread(target=poll, daemon=True).start()
    log.info("Bot started: @%s (%s)", me.username, label)
    return me.username


def clone_bot(token, owner):
    probe = telebot.TeleBot(token).get_me()
    if probe.id in BOTS:
        raise Exception("এই বট আগে থেকেই চালু আছে")
    uname = build(token, [owner], label="clone")
    master.clones.update_one({"_id": probe.id}, {"$set": {"token": token, "owner": owner}}, upsert=True)
    return uname


if __name__ == "__main__":
    mongo = Store()
    master = mongo["master"]
    if not ADMIN_IDS:
        log.warning("⚠️ ADMIN_IDS খালি! Render এ ADMIN_IDS এ আপনার Telegram ID দিন (বটকে /id দিলে ID দেখাবে)।")
    else:
        log.info("Admins loaded: %s", ADMIN_IDS)
    build(BOT_TOKEN, ADMIN_IDS)
    for cl in master.clones.find():
        try:
            build(cl["token"], [cl["owner"]], label="clone")
        except Exception as e:
            log.error("clone start failed: %s", e)
    if BASE_URL:
        threading.Thread(target=keep_alive.ping_loop, args=(BASE_URL, 300), daemon=True).start()
    keep_alive.run()
