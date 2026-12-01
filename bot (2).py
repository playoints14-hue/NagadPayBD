import asyncio, html, logging, os, random, re, time
from collections import defaultdict
from io import BytesIO

import aiosqlite
from PIL import Image, ImageDraw, ImageFont
from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (BufferedInputFile, CallbackQuery, InlineKeyboardButton,
                           InputMediaPhoto, KeyboardButton, Message,
                           ReplyKeyboardMarkup, ReplyKeyboardRemove, Update)
from aiogram.utils.keyboard import InlineKeyboardBuilder

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_IDS = [int(x) for x in os.environ.get("ADMIN_IDS", "").replace(" ", "").split(",") if x]
DATA_DIR = os.environ.get("DATA_DIR", "data")
DBS: dict = {}
TASKS: dict = {}
MAIN_ID = 0

# ───────────── small-caps font helper ─────────────
_SC = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ"))


def sc(s):
    parts = re.split(r"(\{[^}]*\}|<[^>]*>)", s)
    return "".join(p if i % 2 else "".join(_SC.get(c, c) for c in p.lower()) for i, p in enumerate(parts))


def B(t):
    return "<b>" + sc(t) + "</b>"


# ───────────── default texts / settings (all editable from admin panel) ─────────────
D = {
    "ref_reward": "2", "bonus_amount": "1", "bonus_hours": "24", "min_withdraw": "20",
    "currency": "৳", "require_phone": "1", "admin_channel": "", "public_channel": "",
    "t_home": "🏡 " + B("Bot Home Dashboard") + "\n\n▫️ " + sc("Available Balance") + ": <b>{balance} {cur}</b>\n▫️ "
              + sc("Referrals") + ": <b>{refs}</b>\n\n💬 " + sc("Distribution: Instant Nagad / bKash") + "\n\n"
              + sc("After completing all tasks, click 🏡 Menu to withdraw."),
    "t_join": "🚫 " + sc("If you want to continue using this bot, you need to join the channels below:") + "\n\n"
              + sc("After joining, press ✅ Joined."),
    "t_captcha": "🔐 " + B("Verification") + "\n\n" + sc("Type the characters shown in the image to continue."),
    "t_captcha_bad": "❌ " + sc("Wrong captcha. Try again:"),
    "t_phone_ask": "📱 " + sc("Press the button below to share your own phone number (one account per number)."),
    "t_phone_bad": "❌ " + sc("Please share your OWN number with the button."),
    "t_phone_used": "🚫 " + sc("This phone number is already linked to another account."),
    "t_balance": "💰 " + B("My Balance") + "\n\n▫️ " + sc("Balance") + ": <b>{balance} {cur}</b>\n▫️ " + sc("Referrals") + ": <b>{refs}</b>\n▫️ ID: <code>{uid}</code>",
    "t_bonus_ok": "🎁 Bonus received: +{amount} {cur}",
    "t_bonus_wait": "⏳ Next bonus in {h}h {m}m",
    "t_refer": "👥 " + B("Refer & Earn") + "\n\n" + sc("Earn") + " <b>{reward} {cur}</b> " + sc("per referral") + "\n▫️ " + sc("Your referrals") + ": <b>{refs}</b>\n\n🔗 " + sc("Your link") + ":\n<code>{link}</code>",
    "t_ref_ok": "🎉 " + sc("New referral joined!") + " +{amount} {cur}",
    "t_board": "🏆 " + B("Referral Leaderboard") + "\n\n{rows}",
    "t_stats": "📊 " + B("Bot Statistics") + "\n\n▫️ " + sc("Total users") + ": <b>{users}</b>\n▫️ " + sc("Total paid") + ": <b>{paid} {cur}</b>",
    "t_wallet_ask": "🏦 " + B("Set Wallet") + "\n\n" + sc("Send your 11-digit Nagad number:") ,
    "t_wallet_bad": "❌ " + sc("Invalid number. Send 11 digits like 01XXXXXXXXX:"),
    "t_wd_show": "💸 " + B("Withdraw") + "\n\n▫️ " + sc("Balance") + ": <b>{balance} {cur}</b>\n▫️ " + sc("Minimum") + ": <b>{min} {cur}</b>\n🏦 " + sc("Nagad") + ": <code>{wallet}</code>",
    "t_amount_ask": "💵 " + sc("Send the amount you want to withdraw:"),
    "t_amount_bad": "❌ " + sc("Invalid amount. Send a number:"),
    "t_low": "❌ Balance is below the minimum withdraw.",
    "t_wd_done": "✅ " + sc("Withdraw request submitted! You will be notified after review."),
    "t_wd_paid": "✅ " + sc("Your withdraw of {amount} {cur} has been PAID."),
    "t_wd_rej": "❌ " + sc("Your withdraw of {amount} {cur} was rejected and refunded."),
    "t_banned": "🚫 You are banned.",
    "b_balance": "💰 " + sc("Balance"), "b_bonus": "🎁 " + sc("Bonus"), "b_refer": "👥 " + sc("Refer"),
    "b_board": "🏆 " + sc("Leaderboard"), "b_withdraw": "💸 " + sc("Withdraw"), "b_wallet": "🏦 " + sc("Wallet"),
    "b_stats": "📊 " + sc("Stats"), "b_home": "🏡 " + sc("Menu"), "b_joined": "✅ " + sc("Joined"),
    "b_change": "✏️ " + sc("Change"), "b_continue": "✅ " + sc("Continue"), "b_share": "📱 " + sc("Share Number"),
}
SECTIONS = ["home", "balance", "bonus", "refer", "board", "withdraw", "wallet", "stats", "join"]
SET_KEYS = ["ref_reward", "bonus_amount", "bonus_hours", "min_withdraw", "currency", "admin_channel", "public_channel"]
MEDALS = ["🥇", "🥈", "🥉"] + ["🏅"] * 7


# ───────────── database ─────────────
class DB:
    def __init__(self, path):
        self.path = path

    async def init(self):
        self.c = await aiosqlite.connect(self.path)
        self.c.row_factory = aiosqlite.Row
        await self.c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, username TEXT, balance REAL DEFAULT 0,
          referrer INTEGER, refs INTEGER DEFAULT 0, verified INTEGER DEFAULT 0, activated INTEGER DEFAULT 0,
          phone TEXT, banned INTEGER DEFAULT 0, last_bonus INTEGER DEFAULT 0, wallet TEXT, joined INTEGER);
        CREATE TABLE IF NOT EXISTS channels(id INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT, link TEXT, title TEXT);
        CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS withdrawals(id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, amount REAL,
          wallet TEXT, status TEXT, ts INTEGER, pub_chat TEXT, pub_msg INTEGER, pub_text TEXT);
        CREATE TABLE IF NOT EXISTS clones(token TEXT PRIMARY KEY, owner INTEGER);
        """)
        await self.c.commit()

    async def x(self, sql, *a):
        cur = await self.c.execute(sql, a)
        await self.c.commit()
        return cur

    async def one(self, sql, *a):
        return await (await self.c.execute(sql, a)).fetchone()

    async def all(self, sql, *a):
        return await (await self.c.execute(sql, a)).fetchall()

    async def get(self, k):
        r = await self.one("SELECT v FROM settings WHERE k=?", k)
        return r["v"] if r else D.get(k, "")

    async def set(self, k, v):
        await self.x("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", k, v)

    async def user(self, uid):
        return await self.one("SELECT * FROM users WHERE id=?", uid)


async def fl(db, k):
    try:
        return float(await db.get(k))
    except ValueError:
        return float(D.get(k, 0))


async def is_admin(db, uid):
    return uid in ADMIN_IDS or str(uid) == await db.get("owner")


async def tx(db, key, **kw):
    t = await db.get(key)
    try:
        return t.format_map(defaultdict(str, kw))
    except Exception:
        return t


async def ukw(db, u):
    return dict(name=html.escape(u["name"] or ""), uid=u["id"], balance=f"{u['balance']:.2f}",
                cur=await db.get("currency"), refs=u["refs"])


# ───────────── screens ─────────────
async def send_screen(bot, db, chat_id, sec, text, kb=None):
    img = await db.get("img_" + sec)
    if img:
        try:
            return await bot.send_photo(chat_id, img, caption=text, reply_markup=kb)
        except Exception:
            pass
    return await bot.send_message(chat_id, text, reply_markup=kb)


async def show(cb, db, sec, text, kb=None):
    img, m = await db.get("img_" + sec), cb.message
    try:
        if img and m.photo:
            await m.edit_media(InputMediaPhoto(media=img, caption=text), reply_markup=kb)
        elif img:
            await m.delete()
            await send_screen(cb.bot, db, m.chat.id, sec, text, kb)
        elif m.photo:
            await m.delete()
            await cb.bot.send_message(m.chat.id, text, reply_markup=kb)
        else:
            await m.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as e:
        if "not modified" not in str(e):
            log.warning("show: %s", e)


async def back_kb(db, to="home"):
    b = InlineKeyboardBuilder()
    b.button(text=await db.get("b_home") if to == "home" else "◀️ Back", callback_data=to)
    return b.as_markup()


async def home_view(db, u):
    b = InlineKeyboardBuilder()
    for k, c in [("balance", "bal"), ("bonus", "bon"), ("refer", "ref"), ("board", "lb"),
                 ("withdraw", "wd"), ("wallet", "wal"), ("stats", "st")]:
        b.button(text=await db.get("b_" + k), callback_data=c)
    b.adjust(2)
    if await is_admin(db, u["id"]):
        b.row(InlineKeyboardButton(text="🛠 " + sc("Admin Panel"), callback_data="adm"))
    return await tx(db, "t_home", **await ukw(db, u)), b.as_markup()


async def join_view(db, miss):
    b = InlineKeyboardBuilder()
    for c in miss:
        b.button(text="📢 " + c["title"], url=c["link"])
    b.adjust(1)
    b.row(InlineKeyboardButton(text=await db.get("b_joined"), callback_data="chk"))
    return await tx(db, "t_join"), b.as_markup()


async def wd_view(db, u):
    kw = await ukw(db, u)
    kw.update(wallet=html.escape(u["wallet"] or ""), min=f"{await fl(db, 'min_withdraw'):g}")
    b = InlineKeyboardBuilder()
    b.button(text=await db.get("b_change"), callback_data="wd:chg")
    b.button(text=await db.get("b_continue"), callback_data="wd:go")
    b.adjust(2)
    b.row(InlineKeyboardButton(text=await db.get("b_home"), callback_data="home"))
    return await tx(db, "t_wd_show", **kw), b.as_markup()


# ───────────── logic helpers ─────────────
async def missing(bot, db, uid):
    out = []
    for ch in await db.all("SELECT * FROM channels"):
        cid = int(ch["chat"]) if ch["chat"].lstrip("-").isdigit() else ch["chat"]
        try:
            mb = await bot.get_chat_member(cid, uid)
            if mb.status in ("left", "kicked"):
                out.append(ch)
        except Exception as e:
            log.warning("member check failed for %s (is the bot admin there?): %s", ch["chat"], e)
            out.append(ch)
    return out


async def activate(bot, db, u):
    if u["activated"]:
        return
    await db.x("UPDATE users SET activated=1 WHERE id=?", u["id"])
    if u["referrer"]:
        rw = await fl(db, "ref_reward")
        await db.x("UPDATE users SET balance=balance+?, refs=refs+1 WHERE id=?", rw, u["referrer"])
        try:
            await bot.send_message(u["referrer"], await tx(db, "t_ref_ok", amount=f"{rw:g}", cur=await db.get("currency")))
        except Exception:
            pass


def make_captcha():
    code = "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=5))
    img = Image.new("RGB", (300, 110), (245, 245, 250))
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("DejaVuSans-Bold.ttf", 56)
    except Exception:
        f = ImageFont.load_default(size=56)
    for _ in range(9):
        d.line([(random.randint(0, 300), random.randint(0, 110)), (random.randint(0, 300), random.randint(0, 110))],
               fill=(random.randint(90, 200),) * 3, width=2)
    for i, ch in enumerate(code):
        d.text((18 + i * 54 + random.randint(-4, 4), 18 + random.randint(-8, 8)), ch, font=f,
               fill=(random.randint(0, 110), random.randint(0, 110), random.randint(0, 150)))
    buf = BytesIO()
    img.save(buf, "PNG")
    return code, BufferedInputFile(buf.getvalue(), "captcha.png")


async def send_captcha(bot, db, chat_id, state):
    code, f = make_captcha()
    await state.set_state(S.captcha)
    await state.update_data(code=code)
    await bot.send_photo(chat_id, f, caption=await tx(db, "t_captcha"))


async def enter(bot, db, chat_id, uid):
    msg = await bot.send_message(chat_id, "⏳ ▱▱▱▱▱ 0%")
    for f in ["⏳ ▰▰▱▱▱ 40%", "⏳ ▰▰▰▰▱ 80%", "✅ ▰▰▰▰▰ 100%"]:
        await asyncio.sleep(0.35)
        try:
            await msg.edit_text(f)
        except Exception:
            pass
    await msg.delete()
    u = await db.user(uid)
    miss = await missing(bot, db, uid)
    if miss:
        text, kb = await join_view(db, miss)
        await send_screen(bot, db, chat_id, "join", text, kb)
    else:
        await activate(bot, db, u)
        text, kb = await home_view(db, u)
        await send_screen(bot, db, chat_id, "home", text, kb)


# ───────────── router, states, middlewares ─────────────
class S(StatesGroup):
    captcha = State()
    phone = State()
    wallet = State()
    amount = State()
    admin = State()


r = Router()


class DBMW(BaseMiddleware):
    async def __call__(self, h, ev, data):
        data["db"] = DBS[data["bot"].id]
        return await h(ev, data)


class Gate(BaseMiddleware):
    async def __call__(self, h, ev: CallbackQuery, data):
        db, bot = data["db"], data["bot"]
        await data["state"].clear()
        uid = ev.from_user.id
        if await is_admin(db, uid):
            return await h(ev, data)
        u = await db.user(uid)
        if not u or not u["verified"]:
            return await ev.answer("Send /start to verify first.", show_alert=True)
        if u["banned"]:
            return await ev.answer(await db.get("t_banned"), show_alert=True)
        if ev.data != "chk":
            miss = await missing(bot, db, uid)
            if miss:
                text, kb = await join_view(db, miss)
                await show(ev, db, "join", text, kb)
                return await ev.answer()
            await activate(bot, db, u)
        return await h(ev, data)


r.message.outer_middleware(DBMW())
r.callback_query.outer_middleware(DBMW())
r.callback_query.middleware(Gate())


# ───────────── start / verification ─────────────
@r.message(CommandStart())
async def start(m: Message, state: FSMContext, db: DB, bot: Bot, command: CommandObject):
    await state.clear()
    uid = m.from_user.id
    u = await db.user(uid)
    if not u:
        ref = int(command.args) if command.args and command.args.isdigit() else None
        if ref == uid or (ref and not await db.user(ref)):
            ref = None
        await db.x("INSERT INTO users(id,name,username,referrer,joined) VALUES(?,?,?,?,?)",
                   uid, m.from_user.full_name, m.from_user.username, ref, int(time.time()))
        u = await db.user(uid)
    if u["banned"]:
        return await m.answer(await db.get("t_banned"))
    if await is_admin(db, uid) and not u["verified"]:
        await db.x("UPDATE users SET verified=1 WHERE id=?", uid)
        u = await db.user(uid)
    if not u["verified"]:
        return await send_captcha(bot, db, m.chat.id, state)
    await enter(bot, db, m.chat.id, uid)


@r.message(S.captcha)
async def captcha_in(m: Message, state: FSMContext, db: DB, bot: Bot):
    code = (await state.get_data()).get("code", "")
    if (m.text or "").strip().upper() != code:
        await m.answer(await db.get("t_captcha_bad"))
        return await send_captcha(bot, db, m.chat.id, state)
    if await db.get("require_phone") == "1":
        await state.set_state(S.phone)
        kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=await db.get("b_share"), request_contact=True)]],
                                 resize_keyboard=True, one_time_keyboard=True)
        return await m.answer(await db.get("t_phone_ask"), reply_markup=kb)
    await state.clear()
    await db.x("UPDATE users SET verified=1 WHERE id=?", m.from_user.id)
    await enter(bot, db, m.chat.id, m.from_user.id)


@r.message(S.phone, F.contact)
async def phone_in(m: Message, state: FSMContext, db: DB, bot: Bot):
    c, uid = m.contact, m.from_user.id
    if c.user_id != uid:
        return await m.answer(await db.get("t_phone_bad"))
    ph = c.phone_number.lstrip("+")
    if await db.one("SELECT 1 FROM users WHERE phone=? AND id!=?", ph, uid):
        return await m.answer(await db.get("t_phone_used"))
    await db.x("UPDATE users SET phone=?, verified=1 WHERE id=?", ph, uid)
    await state.clear()
    await m.answer("✅", reply_markup=ReplyKeyboardRemove())
    await enter(bot, db, m.chat.id, uid)


@r.message(S.phone)
async def phone_other(m: Message, db: DB):
    await m.answer(await db.get("t_phone_bad"))


# ───────────── user menu ─────────────
@r.callback_query(F.data == "chk")
async def chk(cb: CallbackQuery, db: DB, bot: Bot):
    uid = cb.from_user.id
    miss = await missing(bot, db, uid)
    if miss:
        await cb.answer("❌ Join all channels first!", show_alert=True)
        text, kb = await join_view(db, miss)
        return await show(cb, db, "join", text, kb)
    u = await db.user(uid)
    await activate(bot, db, u)
    text, kb = await home_view(db, u)
    await show(cb, db, "home", text, kb)
    await cb.answer()


@r.callback_query(F.data == "home")
async def home(cb: CallbackQuery, db: DB):
    text, kb = await home_view(db, await db.user(cb.from_user.id))
    await show(cb, db, "home", text, kb)
    await cb.answer()


@r.callback_query(F.data == "bal")
async def bal(cb: CallbackQuery, db: DB):
    u = await db.user(cb.from_user.id)
    await show(cb, db, "balance", await tx(db, "t_balance", **await ukw(db, u)), await back_kb(db))
    await cb.answer()


@r.callback_query(F.data == "bon")
async def bonus(cb: CallbackQuery, db: DB):
    u = await db.user(cb.from_user.id)
    now = int(time.time())
    wait = u["last_bonus"] + int(await fl(db, "bonus_hours") * 3600) - now
    if wait > 0:
        return await cb.answer(await tx(db, "t_bonus_wait", h=wait // 3600, m=wait % 3600 // 60), show_alert=True)
    amt = await fl(db, "bonus_amount")
    await db.x("UPDATE users SET balance=balance+?, last_bonus=? WHERE id=?", amt, now, u["id"])
    await cb.answer(await tx(db, "t_bonus_ok", amount=f"{amt:g}", cur=await db.get("currency")), show_alert=True)


@r.callback_query(F.data == "ref")
async def refer(cb: CallbackQuery, db: DB, bot: Bot):
    u = await db.user(cb.from_user.id)
    kw = await ukw(db, u)
    kw.update(reward=f"{await fl(db, 'ref_reward'):g}", link=f"https://t.me/{(await bot.me()).username}?start={u['id']}")
    await show(cb, db, "refer", await tx(db, "t_refer", **kw), await back_kb(db))
    await cb.answer()


@r.callback_query(F.data == "lb")
async def board(cb: CallbackQuery, db: DB):
    rows = await db.all("SELECT id,refs FROM users WHERE refs>0 AND banned=0 ORDER BY refs DESC LIMIT 10")
    txt = "\n".join(f"{MEDALS[i]} <code>{x['id']}</code> — <b>{x['refs']}</b>" for i, x in enumerate(rows)) or "—"
    await show(cb, db, "board", await tx(db, "t_board", rows=txt), await back_kb(db))
    await cb.answer()


@r.callback_query(F.data == "st")
async def stats(cb: CallbackQuery, db: DB):
    n = (await db.one("SELECT COUNT(*) c FROM users"))["c"]
    p = (await db.one("SELECT COALESCE(SUM(amount),0) s FROM withdrawals WHERE status='paid'"))["s"]
    await show(cb, db, "stats", await tx(db, "t_stats", users=n, paid=f"{p:.2f}", cur=await db.get("currency")), await back_kb(db))
    await cb.answer()


# ───────────── wallet / withdraw ─────────────
async def ask_wallet(cb, db, state, nxt):
    await state.set_state(S.wallet)
    await state.update_data(next=nxt)
    await show(cb, db, "wallet", await db.get("t_wallet_ask"), await back_kb(db))
    await cb.answer()


@r.callback_query(F.data == "wal")
async def wal(cb: CallbackQuery, db: DB, state: FSMContext):
    await ask_wallet(cb, db, state, "home")


@r.callback_query(F.data == "wd:chg")
async def wd_chg(cb: CallbackQuery, db: DB, state: FSMContext):
    await ask_wallet(cb, db, state, "wd")


@r.callback_query(F.data == "wd")
async def wd(cb: CallbackQuery, db: DB, state: FSMContext):
    u = await db.user(cb.from_user.id)
    if not u["wallet"]:
        return await ask_wallet(cb, db, state, "wd")
    text, kb = await wd_view(db, u)
    await show(cb, db, "withdraw", text, kb)
    await cb.answer()


@r.message(S.wallet)
async def wallet_in(m: Message, state: FSMContext, db: DB, bot: Bot):
    t = (m.text or "").strip()
    if not re.fullmatch(r"01\d{9}", t):
        return await m.answer(await db.get("t_wallet_bad"))
    nxt = (await state.get_data()).get("next")
    await db.x("UPDATE users SET wallet=? WHERE id=?", t, m.from_user.id)
    await state.clear()
    u = await db.user(m.from_user.id)
    text, kb = await (wd_view(db, u) if nxt == "wd" else home_view(db, u))
    await send_screen(bot, db, m.chat.id, "withdraw" if nxt == "wd" else "home", text, kb)


@r.callback_query(F.data == "wd:go")
async def wd_go(cb: CallbackQuery, db: DB, state: FSMContext):
    u = await db.user(cb.from_user.id)
    if u["balance"] < await fl(db, "min_withdraw"):
        return await cb.answer(await db.get("t_low"), show_alert=True)
    await state.set_state(S.amount)
    await show(cb, db, "withdraw", await db.get("t_amount_ask"), await back_kb(db))
    await cb.answer()


@r.message(S.amount)
async def amount_in(m: Message, state: FSMContext, db: DB, bot: Bot):
    uid = m.from_user.id
    u = await db.user(uid)
    if not u or u["banned"]:
        return
    try:
        amt = float((m.text or "").strip())
    except ValueError:
        return await m.answer(await db.get("t_amount_bad"))
    if not amt == amt or amt < await fl(db, "min_withdraw") or amt > u["balance"]:
        return await m.answer(await db.get("t_low"))
    res = await db.x("UPDATE users SET balance=balance-? WHERE id=? AND balance>=?", amt, uid, amt)
    if res.rowcount == 0:
        return await m.answer(await db.get("t_low"))
    await state.clear()
    cur = await db.get("currency")
    cw = await db.x("INSERT INTO withdrawals(uid,amount,wallet,status,ts) VALUES(?,?,?,?,?)",
                    uid, amt, u["wallet"], "pending", int(time.time()))
    wid = cw.lastrowid
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Approve", callback_data=f"wdok:{wid}")
    kb.button(text="❌ Reject", callback_data=f"wdno:{wid}")
    adm_text = (f"💸 <b>Withdraw #{wid}</b>\n\n🆔 <code>{uid}</code>\n👤 {html.escape(u['name'] or '')}"
                f"\n💵 <b>{amt:g} {cur}</b>\n🏦 Nagad: <code>{u['wallet']}</code>\n👥 Refs: {u['refs']}")
    targets = [await db.get("admin_channel")] or []
    for t in (targets if targets[0] else ADMIN_IDS):
        try:
            await bot.send_message(int(t) if str(t).lstrip("-").isdigit() else t, adm_text, reply_markup=kb.as_markup())
        except Exception as e:
            log.warning("admin notify failed: %s", e)
    pub = await db.get("public_channel")
    if pub:
        pt = (f"💸 <b>{sc('New Withdraw Request')}</b>\n\n🆔 {sc('User ID')}: <code>{uid}</code>\n💵 {sc('Amount')}: <b>{amt:g} {cur}</b>"
              f"\n🏦 {sc('Number')}: <i>{sc('Hidden')} 🔒</i>\n👥 {sc('Referrals')}: <b>{u['refs']}</b>\n📌 {sc('Status')}: " + "{STATUS}")
        try:
            pm = await bot.send_message(int(pub) if pub.lstrip("-").isdigit() else pub, pt.replace("{STATUS}", "⏳ " + sc("Pending")))
            await db.x("UPDATE withdrawals SET pub_chat=?, pub_msg=?, pub_text=? WHERE id=?", pub, pm.message_id, pt, wid)
        except Exception as e:
            log.warning("public post failed: %s", e)
    u = await db.user(uid)
    _, hk = await home_view(db, u)
    await send_screen(bot, db, m.chat.id, "withdraw", await db.get("t_wd_done"), await back_kb(db))


@r.callback_query(F.data.regexp(r"^wd(ok|no):\d+$"))
async def wd_decide(cb: CallbackQuery, db: DB, bot: Bot):
    if not await is_admin(db, cb.from_user.id):
        return await cb.answer("⛔", show_alert=True)
    ok, wid = cb.data.startswith("wdok"), int(cb.data.split(":")[1])
    w = await db.one("SELECT * FROM withdrawals WHERE id=?", wid)
    if not w or w["status"] != "pending":
        return await cb.answer("Already processed", show_alert=True)
    cur = await db.get("currency")
    await db.x("UPDATE withdrawals SET status=? WHERE id=?", "paid" if ok else "rejected", wid)
    if not ok:
        await db.x("UPDATE users SET balance=balance+? WHERE id=?", w["amount"], w["uid"])
    await cb.message.edit_text(cb.message.html_text + f"\n\n{'✅ PAID' if ok else '❌ REJECTED'} by <code>{cb.from_user.id}</code>")
    if w["pub_chat"]:
        st = "✅ " + sc("Paid") if ok else "❌ " + sc("Rejected")
        try:
            pc = w["pub_chat"]
            await bot.edit_message_text(w["pub_text"].replace("{STATUS}", st), chat_id=int(pc) if pc.lstrip("-").isdigit() else pc,
                                        message_id=w["pub_msg"])
        except Exception:
            pass
    try:
        await bot.send_message(w["uid"], await tx(db, "t_wd_paid" if ok else "t_wd_rej", amount=f"{w['amount']:g}", cur=cur))
    except Exception:
        pass
    await cb.answer("Done")


# ───────────── admin panel ─────────────
async def admin_kb():
    b = InlineKeyboardBuilder()
    for t, c in [("📊 Stats", "adm:st"), ("📢 Channels", "adm:ch"), ("✏️ Texts", "adm:tx"), ("🖼 Images", "adm:im"),
                 ("⚙️ Settings", "adm:se"), ("💬 Message user", "adm:in:msg"), ("💰 Add/Minus balance", "adm:in:bal"),
                 ("📣 Broadcast", "adm:in:bc"), ("🚫 Ban", "adm:in:ban"), ("✅ Unban", "adm:in:unban"),
                 ("🔓 Reset phone lock", "adm:in:unlock"), ("🤖 Clone bot", "adm:in:clone")]:
        b.button(text=t, callback_data=c)
    b.adjust(2)
    b.row(InlineKeyboardButton(text="🏡 Menu", callback_data="home"))
    return b.as_markup()


PROMPTS = {
    "msg": "Send: <code>user_id your message</code>",
    "bal": "Send: <code>user_id amount</code>\n(use a negative amount to subtract)",
    "bc": "Send the broadcast message (text / photo / anything).",
    "ban": "Send the user ID to BAN.", "unban": "Send the user ID to UNBAN.",
    "unlock": "Send the user ID to reset phone lock + verification.",
    "clone": "Create a bot in @BotFather and send its API token here.\nThe clone starts fresh (no users) and you become its admin.",
    "addch": "Send: <code>@channelusername</code> or <code>-100xxxxxxxxxx https://t.me/+invitelink</code>\nBot must be ADMIN in the channel.",
}


async def ch_screen(cb, db):
    chs = await db.all("SELECT * FROM channels")
    b = InlineKeyboardBuilder()
    for c in chs:
        b.button(text=f"🗑 {c['title']}", callback_data=f"adm:chdel:{c['id']}")
    b.adjust(1)
    b.row(InlineKeyboardButton(text="➕ Add channel", callback_data="adm:in:addch"))
    b.row(InlineKeyboardButton(text="◀️ Back", callback_data="adm"))
    await show(cb, db, "admin", f"📢 <b>Channels ({len(chs)})</b>\nTap to delete.", b.as_markup())


@r.message(F.text == "/admin")
async def admin_cmd(m: Message, db: DB):
    if await is_admin(db, m.from_user.id):
        await m.answer("🛠 <b>Admin Panel</b>", reply_markup=await admin_kb())


@r.callback_query(F.data.startswith("adm"))
async def admin_cb(cb: CallbackQuery, db: DB, state: FSMContext):
    if not await is_admin(db, cb.from_user.id):
        return await cb.answer("⛔", show_alert=True)
    p = cb.data.split(":")
    a = p[1] if len(p) > 1 else "main"
    bk = await back_kb(db, "adm")
    if a == "main":
        await show(cb, db, "admin", "🛠 <b>Admin Panel</b>", await admin_kb())
    elif a == "st":
        n = (await db.one("SELECT COUNT(*) c FROM users"))["c"]
        bsum = (await db.one("SELECT COALESCE(SUM(balance),0) s FROM users"))["s"]
        pend = (await db.one("SELECT COUNT(*) c FROM withdrawals WHERE status='pending'"))["c"]
        paid = (await db.one("SELECT COALESCE(SUM(amount),0) s FROM withdrawals WHERE status='paid'"))["s"]
        await show(cb, db, "admin", f"📊 Users: <b>{n}</b>\n💰 Total balances: <b>{bsum:.2f}</b>\n⏳ Pending withdraws: <b>{pend}</b>\n✅ Paid: <b>{paid:.2f}</b>", bk)
    elif a == "ch":
        await ch_screen(cb, db)
    elif a == "chdel":
        await db.x("DELETE FROM channels WHERE id=?", int(p[2]))
        await ch_screen(cb, db)
    elif a == "tx":
        b = InlineKeyboardBuilder()
        for k in D:
            if k[:2] in ("t_", "b_"):
                b.button(text=k, callback_data=f"adm:txe:{k}")
        b.adjust(2)
        b.row(InlineKeyboardButton(text="◀️ Back", callback_data="adm"))
        await show(cb, db, "admin", "✏️ <b>Pick the text/button to edit</b>\nt_ = messages, b_ = button labels.\nPlaceholders like {balance} {cur} {refs} {uid} {name} work.", b.as_markup())
    elif a == "txe":
        await state.set_state(S.admin)
        await state.update_data(act="text:" + p[2])
        await show(cb, db, "admin", f"Current <code>{p[2]}</code>:\n<pre>{html.escape(await db.get(p[2]))}</pre>\nSend the new value (HTML allowed in t_ texts).", bk)
    elif a == "im":
        b = InlineKeyboardBuilder()
        for s in SECTIONS:
            b.button(text=s, callback_data=f"adm:ime:{s}")
        b.adjust(3)
        b.row(InlineKeyboardButton(text="◀️ Back", callback_data="adm"))
        await show(cb, db, "admin", "🖼 <b>Pick the screen to set a picture for</b>", b.as_markup())
    elif a == "ime":
        await state.set_state(S.admin)
        await state.update_data(act="img:" + p[2])
        await show(cb, db, "admin", f"Send a photo for <b>{p[2]}</b> (or send <code>off</code> to remove).", bk)
    elif a == "se":
        b = InlineKeyboardBuilder()
        for k in SET_KEYS:
            b.button(text=f"{k}: {await db.get(k) or '—'}", callback_data=f"adm:see:{k}")
        b.button(text=f"require_phone: {'ON' if await db.get('require_phone') == '1' else 'OFF'}", callback_data="adm:tg")
        b.adjust(1)
        b.row(InlineKeyboardButton(text="◀️ Back", callback_data="adm"))
        await show(cb, db, "admin", "⚙️ <b>Settings</b>\nadmin_channel = private channel ID for withdraw requests\npublic_channel = public channel (@name or ID)", b.as_markup())
    elif a == "tg":
        await db.set("require_phone", "0" if await db.get("require_phone") == "1" else "1")
        cb.data = "adm:se"
        return await admin_cb(cb, db, state)
    elif a == "see":
        await state.set_state(S.admin)
        await state.update_data(act="set:" + p[2])
        await show(cb, db, "admin", f"Send new value for <code>{p[2]}</code> (send <code>-</code> to clear).", bk)
    elif a == "in":
        await state.set_state(S.admin)
        await state.update_data(act=p[2])
        await show(cb, db, "admin", PROMPTS[p[2]], bk)
    await cb.answer()


@r.message(S.admin)
async def admin_input(m: Message, state: FSMContext, db: DB, bot: Bot):
    global MAIN_ID
    if not await is_admin(db, m.from_user.id):
        return
    act = (await state.get_data()).get("act", "")
    await state.clear()
    t = (m.text or "").strip()
    bk = await back_kb(db, "adm")
    try:
        if act.startswith("text:"):
            k = act[5:]
            await db.set(k, m.text if k.startswith("b_") else m.html_text)
            res = "✅ Updated."
        elif act.startswith("img:"):
            s = act[4:]
            if m.photo:
                await db.set("img_" + s, m.photo[-1].file_id)
                res = "✅ Picture saved."
            elif t.lower() == "off":
                await db.set("img_" + s, "")
                res = "✅ Picture removed."
            else:
                res = "❌ Send a photo."
        elif act.startswith("set:"):
            await db.set(act[4:], "" if t == "-" else t)
            res = "✅ Saved."
        elif act == "msg":
            uid, _, text = m.html_text.partition(" ")
            await bot.send_message(int(uid), "📩 <b>Message from Admin</b>\n\n" + text)
            res = "✅ Sent."
        elif act == "bal":
            uid, amt = t.split()[:2]
            amt = float(amt)
            await db.x("UPDATE users SET balance=balance+? WHERE id=?", amt, int(uid))
            try:
                await bot.send_message(int(uid), f"💰 Admin adjusted your balance: {amt:+g} {await db.get('currency')}")
            except Exception:
                pass
            u = await db.user(int(uid))
            res = f"✅ New balance: {u['balance']:.2f}"
        elif act in ("ban", "unban"):
            await db.x("UPDATE users SET banned=? WHERE id=?", 1 if act == "ban" else 0, int(t))
            res = "✅ Done."
        elif act == "unlock":
            await db.x("UPDATE users SET phone=NULL, verified=0 WHERE id=?", int(t))
            res = "✅ Lock reset. User must verify again with /start."
        elif act == "bc":
            ok = 0
            for x in await db.all("SELECT id FROM users WHERE banned=0"):
                try:
                    await bot.copy_message(x["id"], m.chat.id, m.message_id)
                    ok += 1
                except Exception:
                    pass
                await asyncio.sleep(0.05)
            res = f"✅ Delivered to {ok} users."
        elif act == "addch":
            parts = t.split()
            chat = parts[0] if parts[0].lstrip("-").isdigit() or parts[0].startswith("@") else "@" + parts[0]
            cid = int(chat) if chat.lstrip("-").isdigit() else chat
            info = await bot.get_chat(cid)
            link = parts[1] if len(parts) > 1 else (f"https://t.me/{info.username}" if info.username else (info.invite_link or await bot.export_chat_invite_link(cid)))
            await db.x("INSERT INTO channels(chat,link,title) VALUES(?,?,?)", chat, link, info.title or chat)
            res = f"✅ Added {html.escape(info.title or chat)}"
        elif act == "clone":
            test = Bot(t)
            me = await test.get_me()
            await test.session.close()
            if me.id in DBS:
                res = "❌ That bot is already running."
            else:
                await DBS[MAIN_ID].x("INSERT OR REPLACE INTO clones(token,owner) VALUES(?,?)", t, m.from_user.id)
                await start_bot(t, m.from_user.id)
                res = f"✅ Clone @{me.username} is live. Open it and send /start, then /admin."
        else:
            res = "❌ Unknown action."
    except Exception as e:
        res = f"❌ Error: {html.escape(str(e))}"
    await m.answer(res, reply_markup=bk)


# ───────────── runner ─────────────
dp = Dispatcher(storage=MemoryStorage())
dp.include_router(r)


async def safe_feed(bot, upd):
    try:
        await dp.feed_update(bot, upd)
    except Exception:
        log.exception("update failed")


async def poll(bot):
    off = None
    while True:
        try:
            for u in await bot.get_updates(offset=off, timeout=30, allowed_updates=["message", "callback_query"]):
                off = u.update_id + 1
                asyncio.create_task(safe_feed(bot, u))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("poll error: %s", e)
            await asyncio.sleep(3)


async def start_bot(token, owner):
    bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    me = await bot.get_me()
    db = DB(os.path.join(DATA_DIR, f"{me.id}.db"))
    await db.init()
    if not await db.one("SELECT 1 FROM settings WHERE k='owner'"):
        await db.set("owner", str(owner))
    DBS[me.id] = db
    await bot.delete_webhook(drop_pending_updates=True)
    TASKS[me.id] = asyncio.create_task(poll(bot))
    log.info("started @%s", me.username)
    return me


async def main():
    global MAIN_ID
    assert ADMIN_IDS, "Set ADMIN_IDS env var"
    os.makedirs(DATA_DIR, exist_ok=True)
    MAIN_ID = (await start_bot(TOKEN, ADMIN_IDS[0])).id
    for c in await DBS[MAIN_ID].all("SELECT * FROM clones"):
        try:
            await start_bot(c["token"], c["owner"])
        except Exception as e:
            log.warning("clone failed: %s", e)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
