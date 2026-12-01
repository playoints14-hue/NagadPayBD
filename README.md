# Telegram Reward Bot (starter source)
Python 3.11+, aiogram 3 and FastAPI admin panel.

## Setup
1. Create Telegram bot with BotFather.
2. Copy `.env.example` to `.env`; set token, numeric admin ID, and strong panel password.
3. `pip install -r requirements.txt`
4. Run bot: `python bot.py`
5. Run admin: `uvicorn admin_panel:app --host 0.0.0.0 --port 8000`
6. Open panel at `http://localhost:8000` (HTTP Basic credentials from `.env`).

## Admin bot commands
`/admin`, `/set key value`, `/channeladd Title|https://t.me/channel|@channel`,
`/channellist`, `/channelremove ID`, `/credit ID amount`, `/debit ID amount`,
`/ban ID`, `/unban ID`, `/msg ID text`, `/users`.

Set channel chat ID to @username or -100... and add the bot as channel administrator.
Admin private/public channel settings use Telegram channel numeric IDs, e.g. `/set admin_private_channel -100...`.

## Limitations
- Telegram Bot API does not reveal user IP, IMEI or device fingerprint. A real IP/device lock cannot be implemented from bot chat alone.
- Included CAPTCHA is a simple math challenge, not Google reCAPTCHA. Google CAPTCHA requires a hosted Telegram Web App and a verified domain.
- Bot token cloning, per-option image/media uploads, and direct broadcast are not included in this starter; those need secure token onboarding and a media/settings UI.
- Admin web panel is a starter dashboard; protect it behind HTTPS/VPN/firewall before public deployment. Use PostgreSQL for production and persistent hosting.
- This starter does not make or guarantee real-world payments. Verify withdrawal requests manually and test with fake balances first.
Never upload `.env` or your bot token to GitHub.
