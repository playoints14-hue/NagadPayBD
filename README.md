# Nagad Pay Bot — সেটআপ গাইড

কোনো MongoDB / বাইরের ওয়েবসাইট / অ্যাকাউন্ট লাগবে না। শুধু ২টা জিনিস:

| Variable | কী দিবেন |
|---|---|
| `BOT_TOKEN` | @BotFather থেকে পাওয়া বটের টোকেন |
| `ADMIN_IDS` | আপনার টেলিগ্রাম ইউজার আইডি (একাধিক হলে কমা দিয়ে) |

## ডিপ্লয়
1. এই ফোল্ডারের সব ফাইল GitHub Repository তে আপলোড করুন।
2. Render → New → **Web Service** → ওই Repository সিলেক্ট করুন।
3. Build: `pip install -r requirements.txt` | Start: `python main.py`
4. Environment এ শুধু `BOT_TOKEN` আর `ADMIN_IDS` দিন → Deploy।
   (Render নিজেই URL দেয়, `keep_alive.py` প্রতি ৫ মিনিটে নিজেকে পিং করে। চাইলে uptimerobot এ `/health` লিংকে ৫ মিনিটের মনিটর দিন।)

## বট চালু করার পর (সবকিছু বটের ভেতর থেকে)
- `/admin` দিন (বা মেনুর ⚙️ Admin Panel)।
- **Channels → Add Channel**: আগে বটকে চ্যানেলে Admin বানান। পাবলিক: `@username`, প্রাইভেট: `-100xxxxxxxxxx https://t.me/+invite`।
- **Settings**: রেফার রিওয়ার্ড, মিনিমাম উইথড্র, বোনাস, প্রাইভেট (অ্যাডমিন) চ্যানেল, পাবলিক পেআউট চ্যানেল।
- **Edit Texts**: প্রতিটি লেখা বদলান।
- **Set Images**: প্রতিটি স্ক্রিনে আলাদা ছবি (Home, Balance, Referral, New Referral, Wallet, Set Wallet, Wallet Saved, Withdraw, Withdraw Sent, Paid, Rejected, Bonus, Bonus Claimed, Gift, Gift Redeemed, Leaderboard, Stats, Creator, Banned, Admin Panel, Join)। আলাদা ছবি না দিলে মূল সেকশনের ছবি দেখাবে।
- **Clone Bot**: নতুন টোকেন দিলে ফাঁকা ডাটাবেসসহ নতুন বট চালু হবে।

## ডাটা কোথায় থাকে?
- সব ডাটা `data/db.json` ফাইলে সেভ হয় (বিল্ট-ইন ডাটাবেস, `store.py`)।
- Render ফ্রি প্ল্যানে রিডিপ্লয়/রিস্টার্টে ডিস্ক মুছে যেতে পারে, তাই বট প্রতি ৩০ মিনিটে (ডাটা বদলালে) ব্যাকআপ ফাইল প্রথম অ্যাডমিনের চ্যাটে পাঠিয়ে **pin** করে রাখে। ডিস্ক খালি অবস্থায় বট চালু হলে ওই pinned ফাইল থেকে নিজে ডাটা ফেরত আনে।
- ⚠️ অ্যাডমিন চ্যাটের pinned `nagad_backup.json` মেসেজ ডিলিট/আনপিন করবেন না। বটকে অন্তত একবার `/start` দিয়ে রাখুন, নাহলে অ্যাডমিনকে মেসেজ পাঠাতে পারবে না।
- সর্বোচ্চ নিরাপত্তা চাইলে Render এ Persistent Disk যোগ করে `DATA_DIR` ওই পাথে দিন (পেইড)।
