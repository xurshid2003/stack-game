import hashlib
import hmac
import json
import os
import sqlite3
import time
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web

ROOT = Path(__file__).resolve().parent
DB = os.environ.get("STACK_DB", str(ROOT / "leaderboard.sqlite3"))


def initialize():
    with sqlite3.connect(DB) as db:
        db.execute("CREATE TABLE IF NOT EXISTS scores (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, score INTEGER NOT NULL)")


def telegram_user(raw):
    token = os.environ.get("BOT_TOKEN", "")
    if not token:
        raise web.HTTPServiceUnavailable(text="Bot token is not configured")
    try:
        pairs = parse_qsl(raw, strict_parsing=True)
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError()
        signature = data.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError()
        age = time.time() - int(data["auth_date"])
        if age < -60 or age > 86400:
            raise ValueError()
        user = json.loads(data["user"])
        uid = int(user["id"])
        username = user.get("username")
        name = ("@" + str(username) if username else str(user.get("first_name") or "Player"))[:64]
        return uid, name
    except (ValueError, KeyError, TypeError):
        raise web.HTTPUnauthorized(text="Open the game from Telegram")


async def index(request):
    return web.FileResponse(ROOT / "index.html")


async def submit(request):
    try:
        body = await request.json()
        uid, name = telegram_user(body.get("initData", ""))
        score = body.get("score")
        if type(score) is not int or not 0 <= score <= 10000:
            raise web.HTTPBadRequest(text="Invalid score")
    except (ValueError, TypeError, AttributeError):
        raise web.HTTPBadRequest(text="Invalid request")
    with sqlite3.connect(DB) as db:
        db.execute("INSERT INTO scores VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, score=MAX(scores.score, excluded.score)", (uid, name, score))
        own = db.execute("SELECT score FROM scores WHERE user_id=?", (uid,)).fetchone()[0]
        rank = 1 + db.execute("SELECT COUNT(*) FROM scores WHERE score > ? OR (score = ? AND user_id < ?)", (own, own, uid)).fetchone()[0]
    return web.json_response({"ok": True, "rank": rank})


async def ranking(request):
    with sqlite3.connect(DB) as db:
        rows = db.execute("SELECT name, score FROM scores ORDER BY score DESC, user_id ASC LIMIT 100").fetchall()
    return web.json_response({"players": [{"name": n, "score": s} for n, s in rows]})


def make_app():
    initialize()
    app = web.Application(client_max_size=32768)
    app.add_routes([web.get("/", index), web.post("/api/score", submit), web.get("/api/leaderboard", ranking)])
    return app


if __name__ == "__main__":
    web.run_app(make_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))


