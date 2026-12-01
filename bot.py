import os, sqlite3, time, random, asyncio
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.context import FSMContext
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
load_dotenv()
TOKEN=os.getenv("BOT_TOKEN",""); ADMINS={int(x) for x in os.getenv("ADMIN_IDS","").split(",") if x.strip().isdigit()}; DB=os.getenv("DATABASE_PATH","bot.db")
if not TOKEN: raise RuntimeError("Set BOT_TOKEN in .env")
def db():
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c
def init():
 with db() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT,balance REAL DEFAULT 0,referrer INTEGER,refs INTEGER DEFAULT 0,joined INTEGER,verified INTEGER DEFAULT 0,banned INTEGER DEFAULT 0,phone TEXT,method TEXT,last_bonus INTEGER DEFAULT 0);
  CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
  CREATE TABLE IF NOT EXISTS channels(id INTEGER PRIMARY KEY AUTOINCREMENT,title TEXT,url TEXT,chat_id TEXT);
  CREATE TABLE IF NOT EXISTS withdrawals(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER,amount REAL,method TEXT,phone TEXT,status TEXT DEFAULT 'pending',created INTEGER);''')
  for k,v in {"home_text":"🏡 ʙᴏᴛ ʜᴏᴍᴇ ᴅᴀꜱʜʙᴏᴀʀᴅ","ref_reward":"2","bonus":"1","min_withdraw":"20","bonus_hours":"24","admin_private_channel":"","public_channel":""}.items(): c.execute("INSERT OR IGNORE INTO settings VALUES(?,?)",(k,v))
def s(k,d=""):
 with db() as c:
  r=c.execute("SELECT value FROM settings WHERE key=?",(k,)).fetchone(); return r["value"] if r else d
def u(uid):
 with db() as c:return c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
def admin(uid):return uid in ADMINS
def kb():return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="💰 ব্যালেন্স"),KeyboardButton(text="🎁 বোনাস")],[KeyboardButton(text="👥 রেফার"),KeyboardButton(text="🏆 লিডারবোর্ড")],[KeyboardButton(text="💸 উত্তোলন"),KeyboardButton(text="👤 প্রোফাইল")]],resize_keyboard=True)
def ik(ch):return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="➕ "+x["title"],url=x["url"])] for x in ch]+[[InlineKeyboardButton(text="✅ যাচাই",callback_data="joined")]])
bot=Bot(TOKEN,default=DefaultBotProperties(parse_mode=ParseMode.HTML)); dp=Dispatcher()
class StateForm(StatesGroup): captcha=State(); phone=State(); amount=State()
async def missing(uid):
 with db() as c: ch=c.execute("SELECT * FROM channels").fetchall()
 out=[]
 for x in ch:
  try:
   m=await bot.get_chat_member(x["chat_id"],uid)
   if m.status in ("left","kicked"):out.append(x)
  except:out.append(x)
 return out
async def gate(m):
 if not u(m.from_user.id) or not u(m.from_user.id)["verified"]:await m.answer("প্রথমে /start দিন।");return False
 if u(m.from_user.id)["banned"]:await m.answer("⛔ অ্যাকাউন্ট বন্ধ।");return False
 ch=await missing(m.from_user.id)
 if ch:await m.answer("🚫 সব চ্যানেলে যোগ দিন:",reply_markup=ik(ch));return False
 return True
@dp.message(CommandStart())
async def start(m:Message,st:FSMContext):
 uid=m.from_user.id; parts=m.text.split(); ref=int(parts[1]) if len(parts)>1 and parts[1].isdigit() and int(parts[1])!=uid else None
 with db() as c:c.execute("INSERT OR IGNORE INTO users(id,name,referrer,joined) VALUES(?,?,?,?)",(uid,m.from_user.full_name,ref,int(time.time())))
 if u(uid)["verified"]:
  ch=await missing(uid)
  if ch:return await m.answer("চালিয়ে যেতে সব চ্যানেলে যোগ দিন:",reply_markup=ik(ch))
  return await m.answer(s("home_text"),reply_markup=kb())
 a,b=random.randint(2,9),random.randint(2,9);await st.set_state(StateForm.captcha);await st.update_data(ans=a+b)
 await m.answer(f"✨ নিরাপত্তা যাচাই হচ্ছে... ▰▰▱▱▱\n🤖 CAPTCHA: <b>{a} + {b} = ?</b> উত্তর লিখুন।")
@dp.message(StateForm.captcha)
async def cap(m:Message,st:FSMContext):
 d=await st.get_data()
 if not (m.text and m.text.strip().isdigit() and int(m.text.strip())==d["ans"]):return await m.answer("❌ ভুল উত্তর। আবার চেষ্টা করুন।")
 uid=m.from_user.id
 with db() as c:
  c.execute("UPDATE users SET verified=1 WHERE id=?",(uid,)); ref=u(uid)["referrer"]
  if ref:
   val=float(s("ref_reward","2"));c.execute("UPDATE users SET balance=balance+?,refs=refs+1 WHERE id=?",(val,ref))
 await st.clear();ch=await missing(uid)
 if ch:return await m.answer("🚫 বট ব্যবহার করতে সব চ্যানেলে যোগ দিন:",reply_markup=ik(ch))
 await m.answer("✅ Verified!\n"+s("home_text"),reply_markup=kb())
@dp.callback_query(F.data=="joined")
async def joined(q:CallbackQuery):
 ch=await missing(q.from_user.id)
 if ch:return await q.answer("সব চ্যানেলে যোগ দিয়ে আবার যাচাই করুন।",show_alert=True)
 await q.message.answer(s("home_text"),reply_markup=kb());await q.answer()
@dp.message(F.text=="💰 ব্যালেন্স")
async def balance(m):
 if await gate(m):await m.answer(f"💎 Available Balance: <b>{u(m.from_user.id)['balance']:.2f} টাকা</b>")
@dp.message(F.text=="🎁 বোনাস")
async def bonus(m):
 if not await gate(m):return
 now=int(time.time());x=u(m.from_user.id);hrs=int(s("bonus_hours","24"))
 if now-x["last_bonus"]<hrs*3600:return await m.answer("⏳ বোনাসের সময় এখনো হয়নি।")
 amt=float(s("bonus","1"))
 with db() as c:c.execute("UPDATE users SET balance=balance+?,last_bonus=? WHERE id=?",(amt,now,m.from_user.id))
 await m.answer(f"🎉 {amt:.2f} টাকা বোনাস পেয়েছেন!")
@dp.message(F.text=="👥 রেফার")
async def ref(m):
 if not await gate(m):return
 me=await bot.get_me();x=u(m.from_user.id);await m.answer(f"👥 রেফার: {x['refs']}\nপ্রতি রেফারে: {s('ref_reward','2')} টাকা\nhttps://t.me/{me.username}?start={m.from_user.id}")
@dp.message(F.text=="🏆 লিডারবোর্ড")
async def leaders(m):
 if not await gate(m):return
 with db() as c:r=c.execute("SELECT id,refs FROM users ORDER BY refs DESC LIMIT 10").fetchall()
 await m.answer("🏆 Top Referrers\n"+"\n".join(f"{i+1}. <code>{x['id']}</code> — {x['refs']}" for i,x in enumerate(r)))
@dp.message(F.text=="👤 প্রোফাইল")
async def profile(m):
 if await gate(m):
  x=u(m.from_user.id);await m.answer(f"ID: <code>{x['id']}</code>\nBalance: {x['balance']:.2f}\nRefs: {x['refs']}\nPayment: {x['method'] or 'সেট করা নেই'}")
@dp.message(F.text=="💸 উত্তোলন")
async def withdraw(m,st:FSMContext):
 if not await gate(m):return
 x=u(m.from_user.id)
 if not x["phone"]:await st.set_state(StateForm.phone);return await m.answer("বিকাশ/নগদ ১১ ডিজিটের নম্বর দিন:")
 await st.update_data(phone=x["phone"],method=x["method"]);await st.set_state(StateForm.amount);await m.answer(f"নম্বর: <code>{x['phone']}</code> ({x['method']})\nনম্বর বদলাতে /changephone\nকত টাকা তুলবেন? সর্বনিম্ন {s('min_withdraw','20')}")
@dp.message(Command("changephone"))
async def change(m,st):
 if await gate(m):await st.set_state(StateForm.phone);await m.answer("নতুন ১১ ডিজিটের নম্বর দিন:")
@dp.message(StateForm.phone)
async def phone(m,st):
 p=(m.text or "").strip()
 if not p.isdigit() or len(p)!=11 or not p.startswith("01"):return await m.answer("সঠিক ১১ ডিজিটের নম্বর দিন।")
 await st.update_data(phone=p);await st.set_state(StateForm.amount);await m.answer("পেমেন্ট মাধ্যম লিখুন: বিকাশ অথবা নগদ")
 await st.update_data(set_method=True)
@dp.message(StateForm.amount)
async def amount(m,st):
 d=await st.get_data()
 if d.get("set_method"):
  method=(m.text or "").strip()
  if method not in ("বিকাশ","নগদ"):return await m.answer("বিকাশ অথবা নগদ লিখুন।")
  await st.update_data(method=method,set_method=False);return await m.answer("এখন উত্তোলনের পরিমাণ লিখুন:")
 try:amt=float(m.text)
 except:return await m.answer("সঠিক পরিমাণ লিখুন।")
 uid=m.from_user.id;minimum=float(s("min_withdraw","20"))
 with db() as c:
  x=c.execute("SELECT balance FROM users WHERE id=?",(uid,)).fetchone()
  if amt<minimum:return await m.answer(f"সর্বনিম্ন {minimum} টাকা।")
  if amt>x["balance"]:return await m.answer("পর্যাপ্ত ব্যালেন্স নেই।")
  c.execute("UPDATE users SET balance=balance-?,phone=?,method=? WHERE id=?",(amt,d["phone"],d["method"],uid))
  c.execute("INSERT INTO withdrawals(user_id,amount,method,phone,created) VALUES(?,?,?,?,?)",(uid,amt,d["method"],d["phone"],int(time.time())))
  wid=c.execute("SELECT last_insert_rowid()").fetchone()[0]
 await st.clear();await m.answer(f"✅ উত্তোলন অনুরোধ #{wid} জমা হয়েছে।")
 if s("admin_private_channel"):
  await bot.send_message(int(s("admin_private_channel")),f"💸 Withdrawal #{wid}\nUser: <code>{uid}</code>\nAmount: {amt}\nMethod: {d['method']}\nPhone: <code>{d['phone']}</code>",reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Approve",callback_data=f"wdok:{wid}"),InlineKeyboardButton(text="Reject",callback_data=f"wdno:{wid}")]]))
 if s("public_channel"):
  await bot.send_message(int(s("public_channel")),f"💸 Withdrawal\nUser ID: <code>{uid}</code>\nAmount: {amt}\nPhone: <code>{d['phone'][:3]}•••••{d['phone'][-3:]}</code>\nReferrals: {u(uid)['refs']}")
@dp.callback_query(F.data.startswith(("wdok:","wdno:")))
async def wd(q):
 if not admin(q.from_user.id):return await q.answer("Admin only",show_alert=True)
 action,wid=q.data.split(":");wid=int(wid)
 with db() as c:
  w=c.execute("SELECT * FROM withdrawals WHERE id=? AND status='pending'",(wid,)).fetchone()
  if not w:return await q.answer("Already processed",show_alert=True)
  if action=="wdok":c.execute("UPDATE withdrawals SET status='approved' WHERE id=?",(wid,));text="উত্তোলন অনুমোদিত।"
  else:c.execute("UPDATE withdrawals SET status='rejected' WHERE id=?",(wid,));c.execute("UPDATE users SET balance=balance+? WHERE id=?",(w["amount"],w["user_id"]));text="উত্তোলন বাতিল; টাকা ফেরত।"
 await bot.send_message(w["user_id"],text);await q.message.edit_text(q.message.text+"\n"+text);await q.answer()
@dp.message(Command("admin"))
async def adminhelp(m):
 if admin(m.from_user.id):await m.answer("Admin commands:\n/set key value\n/channeladd Title|url|chat_id\n/channellist\n/channelremove ID\n/credit ID amount\n/debit ID amount\n/ban ID\n/unban ID\n/msg ID text\n/users")
@dp.message(Command("set"))
async def setcmd(m):
 if not admin(m.from_user.id):return
 try:
  _,k,v=m.text.split(maxsplit=2)
  with db() as c:c.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(k,v))
  await m.answer("Setting saved.")
 except:await m.answer("Usage: /set key value")
@dp.message(Command("channeladd"))
async def addch(m):
 if not admin(m.from_user.id):return
 try:
  title,url,cid=m.text.split(maxsplit=1)[1].split("|")
  with db() as c:c.execute("INSERT INTO channels(title,url,chat_id) VALUES(?,?,?)",(title.strip(),url.strip(),cid.strip()))
  await m.answer("Channel added. Add bot as admin to verify members.")
 except:await m.answer("Format: /channeladd Title|https://t.me/channel|@channel")
@dp.message(Command("channellist"))
async def listch(m):
 if admin(m.from_user.id):
  with db() as c:r=c.execute("SELECT * FROM channels").fetchall()
  await m.answer("\n".join(f"{x['id']} {x['title']} {x['url']}" for x in r) or "No channels")
@dp.message(Command("channelremove"))
async def rmch(m):
 if not admin(m.from_user.id):return
 try:
  with db() as c:c.execute("DELETE FROM channels WHERE id=?",(int(m.text.split()[1]),))
  await m.answer("Removed.")
 except:await m.answer("Usage: /channelremove ID")
@dp.message(Command("credit"))
@dp.message(Command("debit"))
async def adjust(m):
 if not admin(m.from_user.id):return
 try:
  cmd,uid,amt=m.text.split();amt=float(amt)*(1 if cmd=="/credit" else -1)
  with db() as c:c.execute("UPDATE users SET balance=balance+? WHERE id=?",(amt,int(uid)))
  await m.answer("Balance updated.")
 except:await m.answer("Usage: /credit ID amount")
@dp.message(Command("ban"))
@dp.message(Command("unban"))
async def ban(m):
 if not admin(m.from_user.id):return
 try:
  with db() as c:c.execute("UPDATE users SET banned=? WHERE id=?",(1 if m.text.startswith("/ban") else 0,int(m.text.split()[1])))
  await m.answer("Updated.")
 except:await m.answer("Usage: /ban ID")
@dp.message(Command("msg"))
async def msg(m):
 if not admin(m.from_user.id):return
 try:_,uid,body=m.text.split(maxsplit=2);await bot.send_message(int(uid),body);await m.answer("Sent.")
 except:await m.answer("Usage: /msg ID message")
@dp.message(Command("users"))
async def users(m):
 if admin(m.from_user.id):
  with db() as c:n=c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
  await m.answer(f"Total users: {n}")
async def main():init();await dp.start_polling(bot)
if __name__=="__main__":asyncio.run(main())
