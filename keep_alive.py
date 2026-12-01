"""Render keep-alive: tiny web server + self-ping every 5 minutes."""
import os
import time
import logging
import requests
from flask import Flask

app = Flask(__name__)
log = logging.getLogger("keep_alive")


@app.route("/")
def home():
    return "✅ Bot is running"


@app.route("/health")
def health():
    return "OK", 200


def ping_loop(base_url, interval=300):
    """Hit our own /health every `interval` seconds (default 5 min)."""
    url = base_url.rstrip("/") + "/health"
    while True:
        time.sleep(interval)
        try:
            r = requests.get(url, timeout=20)
            log.info("keep-alive ping %s -> %s", url, r.status_code)
        except Exception as e:  # noqa
            log.warning("keep-alive ping failed: %s", e)


def run():
    port = int(os.environ.get("PORT", 10000))
    try:
        from waitress import serve
        serve(app, host="0.0.0.0", port=port, threads=8)
    except ImportError:
        app.run(host="0.0.0.0", port=port, threaded=True)
