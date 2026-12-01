import os, sqlite3, secrets
from dotenv import load_dotenv
from fastapi import FastAPI, Depends, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
load_dotenv(); app=FastAPI(title="Reward Bot Admin"); security=HTTPBasic(); DB=os.getenv("DATABASE_PATH","bot.db")
def auth(c:HTTPBasicCredentials=Depends(security)):
 if not (secrets.compare_digest(c.username,os.getenv("ADMIN_PANEL_USER","admin")) and secrets.compare_digest(c.password,os.getenv("ADMIN_PANEL_PASSWORD","change-me"))):raise HTTPException(401,headers={"WWW-Authenticate":"Basic"})
def db():
 c=sqlite3.connect(DB);c.row_factory=sqlite3.Row;return c
@app.get("/",response_class=HTMLResponse)
def home(_=Depends(auth)):
 with db() as c:
  n=c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
  users=c.execute("SELECT id,name,balance,refs,banned FROM users ORDER BY joined DESC LIMIT 100").fetchall()
  settings=c.execute("SELECT * FROM settings").fetchall(); channels=c.execute("SELECT * FROM channels").fetchall()
  pending=c.execute("SELECT * FROM withdrawals WHERE status='pending'").fetchall()
 def table(headers,rows):return "<table><tr>"+"".join(f"<th>{h}</th>" for h in headers)+"</tr>"+"".join("<tr>"+"".join(f"<td>{v}</td>" for v in row)+"</tr>" for row in rows)+"</table>"
 css="<style>body{background:#07111f;color:#eaf2ff;font:15px Arial;padding:20px}h1{color:#18d3a0}section{background:#0e1a2b;border:1px solid #24364e;border-radius:12px;padding:15px;margin:12px 0;overflow:auto}input,button{padding:9px;margin:4px;background:#07111f;color:white;border:1px solid #345;border-radius:7px}button{background:#18a982}table{border-collapse:collapse;width:100%}td,th{padding:7px;border-bottom:1px solid #345;text-align:left}</style>"
 return css+f"<h1>🏡 Bot Admin</h1><p>Total users: {n}</p>"+''.join([
 "<section><h2>Update setting</h2><form method='post' action='/setting'><input name='key' placeholder='key'><input name='value' placeholder='value'><button>Save</button></form><small>home_text, ref_reward, bonus, min_withdraw, bonus_hours, admin_private_channel, public_channel</small></section>",
 "<section><h2>Add channel</h2><form method='post' action='/channel'><input name='title' placeholder='title'><input name='url' placeholder='https://t.me/...'><input name='chat_id' placeholder='@channel or -100...'><button>Add</button></form></section>",
 "<section><h2>Balance</h2><form method='post' action='/balance'><input name='uid' placeholder='User ID'><input name='amount' type='number' step='.01' placeholder='+/- amount'><button>Apply</button></form></section>",
 "<section><h2>Ban / Unban</h2><form method='post' action='/ban'><input name='uid' placeholder='User ID'><button name='value' value='1'>Ban</button><button name='value' value='0'>Unban</button></form></section>",
 "<section><h2>Pending withdrawals</h2>"+table(["ID","User","Amount","Method","Phone"],[[x["id"],x["user_id"],x["amount"],x["method"],x["phone"]] for x in pending])+"</section>",
 "<section><h2>Channels</h2>"+table(["ID","Title","URL","Chat ID"],[[x["id"],x["title"],x["url"],x["chat_id"]] for x in channels])+"</section>",
 "<section><h2>Settings</h2>"+table(["Key","Value"],[[x["key"],x["value"]] for x in settings])+"</section>",
 "<section><h2>Users</h2>"+table(["ID","Name","Balance","Refs","Banned"],[[x["id"],x["name"],x["balance"],x["refs"],x["banned"]] for x in users])+"</section>"])
@app.post("/setting")
def setting(key:str=Form(...),value:str=Form(...),_=Depends(auth)):
 with db() as c:c.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,value))
 return RedirectResponse("/",303)
@app.post("/channel")
def channel(title:str=Form(...),url:str=Form(...),chat_id:str=Form(...),_=Depends(auth)):
 with db() as c:c.execute("INSERT INTO channels(title,url,chat_id) VALUES(?,?,?)",(title,url,chat_id))
 return RedirectResponse("/",303)
@app.post("/balance")
def balance(uid:int=Form(...),amount:float=Form(...),_=Depends(auth)):
 with db() as c:c.execute("UPDATE users SET balance=balance+? WHERE id=?",(amount,uid))
 return RedirectResponse("/",303)
@app.post("/ban")
def ban(uid:int=Form(...),value:int=Form(...),_=Depends(auth)):
 with db() as c:c.execute("UPDATE users SET banned=? WHERE id=?",(value,uid))
 return RedirectResponse("/",303)
