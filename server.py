from contextlib import closing
import hashlib
import hmac
import json
import os
import sqlite3
import time
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web

import battleship
import checkers
import juftlik
import skanvord
import soztop

ROOT = Path(__file__).resolve().parent
DB = os.environ.get("STACK_DB", str(ROOT / "leaderboard.sqlite3"))


def initialize():
    with closing(sqlite3.connect(DB)) as db, db:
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


async def stack_game(request):
    return web.FileResponse(ROOT / "stack.html")


async def tile_game(request):
    return web.FileResponse(ROOT / "tile2048.html")


async def submit(request):
    try:
        body = await request.json()
        uid, name = telegram_user(body.get("initData", ""))
        score = body.get("score")
        if type(score) is not int or not 0 <= score <= 10000:
            raise web.HTTPBadRequest(text="Invalid score")
    except (ValueError, TypeError, AttributeError):
        raise web.HTTPBadRequest(text="Invalid request")
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("INSERT INTO scores VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, score=MAX(scores.score, excluded.score)", (uid, name, score))
        own = db.execute("SELECT score FROM scores WHERE user_id=?", (uid,)).fetchone()[0]
        rank = 1 + db.execute("SELECT COUNT(*) FROM scores WHERE score > ? OR (score = ? AND user_id < ?)", (own, own, uid)).fetchone()[0]
    return web.json_response({"ok": True, "rank": rank})


async def ranking(request):
    with closing(sqlite3.connect(DB)) as db, db:
        rows = db.execute("SELECT name, score FROM scores ORDER BY score DESC, user_id ASC LIMIT 100").fetchall()
    return web.json_response({"players": [{"name": n, "score": s} for n, s in rows]})


import datetime
import json
import random

MISSION_TARGETS = {"best": [10, 25, 50], "coins": [5, 15], "perfect": [5, 20], "games": [3, 5]}


def today():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def daily_state(old=None):
    day = today()
    if isinstance(old, dict) and old.get("day") == day:
        return old
    rng = random.Random(day)
    keys = rng.sample(list(MISSION_TARGETS), 3)
    missions = []
    for key in keys:
        target = rng.choice(MISSION_TARGETS[key])
        hard = target >= {"best": 25, "coins": 15, "perfect": 20, "games": 5}[key]
        missions.append({"key": key, "target": target, "reward": 20 if hard else 10})
    return {"day": day, "missions": missions, "progress": dict.fromkeys(MISSION_TARGETS, 0), "paid": []}


def new_profile(legacy):
    legacy = legacy if isinstance(legacy, dict) else {}
    def number(key, limit):
        v = legacy.get(key, 0)
        return min(limit, max(0, v)) if type(v) is int else 0
    owned = legacy.get("owned", [])
    owned = sorted({0} | {i for i in owned if type(i) is int and 0 <= i <= 40}) if isinstance(owned, list) else [0]
    skin = number("skin", 40)
    return {"coins": number("coins", 1000000), "best": number("best", 10000),
            "owned": owned, "skin": skin if skin in owned else 0, "daily": daily_state()}


def apply_event(p, event):
    d = p["daily"] = daily_state(p.get("daily"))
    progress = d["progress"]
    kind = event.get("kind")
    if kind == "place":
        score = event.get("score")
        if type(score) is not int or not 1 <= score <= 10000:
            raise ValueError("Invalid score")
        p["best"] = max(p["best"], score)
        progress["best"] = max(progress["best"], score)
        if event.get("perfect") is True:
            p["coins"] += 1
            progress["coins"] += 1
            progress["perfect"] += 1
    elif kind == "game":
        progress["games"] += 1
    elif kind == "buy":
        i = event.get("skin")
        if type(i) is not int or not 1 <= i <= 40:
            raise ValueError("Invalid skin")
        if i not in p["owned"]:
            price = 100 if i <= 20 else 250 if i <= 30 else 500
            if p["coins"] < price:
                raise ValueError("Not enough coins")
            p["coins"] -= price
            p["owned"].append(i)
    elif kind == "equip":
        i = event.get("skin")
        if type(i) is not int or i not in p["owned"]:
            raise ValueError("Skin not owned")
        p["skin"] = i
    else:
        raise ValueError("Invalid event")
    for m in d["missions"]:
        if m["key"] not in d["paid"] and progress[m["key"]] >= m["target"]:
            p["coins"] += m["reward"]
            d["paid"].append(m["key"])


async def profile_sync(request):
    try:
        body = await request.json()
        uid, name = telegram_user(body.get("initData", ""))
        events = body.get("events", [])
        if not isinstance(events, list) or len(events) > 100:
            raise ValueError("Invalid events")
        with closing(sqlite3.connect(DB)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM profiles WHERE user_id=?", (uid,)).fetchone()
            p = json.loads(row[0]) if row else new_profile(body.get("legacy"))
            old = db.execute("SELECT score FROM scores WHERE user_id=?", (uid,)).fetchone()
            if old:
                p["best"] = max(p["best"], old[0])
            p["daily"] = daily_state(p.get("daily"))
            for event in events:
                eid = event.get("id")
                if not isinstance(eid, str) or not 1 <= len(eid) <= 80:
                    raise ValueError("Invalid event ID")
                if db.execute("SELECT 1 FROM profile_events WHERE user_id=? AND event_id=?", (uid, eid)).fetchone():
                    continue
                apply_event(p, event)
                db.execute("INSERT INTO profile_events VALUES (?, ?)", (uid, eid))
            db.execute("INSERT INTO profiles VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET data=excluded.data", (uid, json.dumps(p)))
            db.execute("INSERT INTO scores VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, score=MAX(scores.score, excluded.score)", (uid, name, p["best"]))
        return web.json_response({"profile": p})
    except (ValueError, TypeError, AttributeError):
        raise web.HTTPBadRequest(text="Invalid profile request")



async def tile_score(request):
    try:
        body = await request.json()
        uid, name = telegram_user(body.get("initData", ""))
        score = body.get("score")
        if type(score) is not int or not 0 <= score <= 1000000000:
            raise ValueError("Invalid score")
    except (ValueError, TypeError, AttributeError):
        raise web.HTTPBadRequest(text="Invalid score request")
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("INSERT INTO tile_scores VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, score=MAX(tile_scores.score, excluded.score)", (uid, name, score))
        best = db.execute("SELECT score FROM tile_scores WHERE user_id=?", (uid,)).fetchone()[0]
    return web.json_response({"best": best})


async def tile_ranking(request):
    with closing(sqlite3.connect(DB)) as db, db:
        rows = db.execute("SELECT name, score FROM tile_scores ORDER BY score DESC, user_id ASC LIMIT 100").fetchall()
    return web.json_response({"players": [{"name": n, "score": v} for n, v in rows]})


async def catch_score(request):
    try:
        body = await request.json()
        uid, name = telegram_user(body.get("initData", ""))
        score = body.get("score")
        if type(score) is not int or not 0 <= score <= 1000000000:
            raise ValueError("Invalid score")
    except (ValueError, TypeError, AttributeError):
        raise web.HTTPBadRequest(text="Invalid score request")
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("INSERT INTO catch_scores VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, score=MAX(catch_scores.score, excluded.score)", (uid, name, score))
        best = db.execute("SELECT score FROM catch_scores WHERE user_id=?", (uid,)).fetchone()[0]
    return web.json_response({"best": best})


async def catch_ranking(request):
    with closing(sqlite3.connect(DB)) as db, db:
        rows = db.execute("SELECT name, score FROM catch_scores ORDER BY score DESC, user_id ASC LIMIT 100").fetchall()
    return web.json_response({"players": [{"name": n, "score": v} for n, v in rows]})


async def catch_game(request):
    return web.FileResponse(ROOT / "catchup.html")


async def catch_skins(request):
    try:
        body = await request.json()
        uid, _ = telegram_user(body.get("initData", ""))
        selected = body.get("skins")
        if selected is not None:
            if not isinstance(selected, dict) or any(type(selected.get(k)) is not int or not 0 <= selected[k] < 10 for k in ("ball", "road")):
                raise ValueError("Invalid skins")
        with closing(sqlite3.connect(DB)) as db, db:
            if selected is not None:
                db.execute("INSERT INTO catch_skins VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET ball=excluded.ball, road=excluded.road", (uid, selected["ball"], selected["road"]))
            row = db.execute("SELECT ball, road FROM catch_skins WHERE user_id=?", (uid,)).fetchone()
        return web.json_response({"skins": {"ball": row[0], "road": row[1]} if row else {"ball": 0, "road": 0}})
    except (ValueError, TypeError, AttributeError):
        raise web.HTTPBadRequest(text="Invalid skin request")



CATCH_PRICES = [0, 100, 100, 250, 250, 500, 500, 1000, 1000, 1000]


def catch_wallet_initial(db, uid):
    row = db.execute("SELECT ball, road FROM catch_skins WHERE user_id=?", (uid,)).fetchone()
    ball, road = row if row else (0, 0)
    return {"gems": 0, "owned": {"ball": sorted({0, ball}), "road": sorted({0, road})},
            "selected": {"ball": ball, "road": road}}


def catch_wallet_action(wallet, action):
    kind = action.get("kind")
    if kind == "stage":
        stage = action.get("stage")
        run = action.get("run")
        if type(stage) is not int or not 1 <= stage <= 10000 or not isinstance(run, str) or not 1 <= len(run) <= 50:
            raise ValueError("Invalid stage")
        return "stage:" + run + ":" + str(stage), 10
    if kind == "gem":
        return None, 1
    if kind in ("buy", "equip"):
        category, index = action.get("category"), action.get("index")
        if category not in ("ball", "road") or type(index) is not int or not 0 <= index < 10:
            raise ValueError("Invalid skin")
        if kind == "buy":
            if index not in wallet["owned"][category]:
                if wallet["gems"] < CATCH_PRICES[index]:
                    raise ValueError("Not enough gems")
                wallet["gems"] -= CATCH_PRICES[index]
                wallet["owned"][category].append(index)
        else:
            if index not in wallet["owned"][category]:
                raise ValueError("Skin not owned")
            wallet["selected"][category] = index
        return None, 0
    raise ValueError("Invalid action")


async def catch_store(request):
    try:
        body = await request.json()
        uid, _ = telegram_user(body.get("initData", ""))
        actions = body.get("actions", [])
        if not isinstance(actions, list) or len(actions) > 100:
            raise ValueError("Invalid actions")
        with closing(sqlite3.connect(DB)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM catch_wallets WHERE user_id=?", (uid,)).fetchone()
            wallet = json.loads(row[0]) if row else catch_wallet_initial(db, uid)
            for action in actions:
                eid = action.get("id")
                if not isinstance(eid, str) or not 1 <= len(eid) <= 100:
                    raise ValueError("Invalid action ID")
                if db.execute("SELECT 1 FROM catch_wallet_events WHERE user_id=? AND event_id=?", (uid, eid)).fetchone():
                    continue
                # Stage IDs are derived from the run and stage to prevent duplicate rewards.
                stage_id = None
                if action.get("kind") == "stage":
                    run, stage = action.get("run"), action.get("stage")
                    if not isinstance(run, str) or type(stage) is not int:
                        raise ValueError("Invalid stage")
                    stage_id = "stage:" + run + ":" + str(stage)
                    if db.execute("SELECT 1 FROM catch_wallet_events WHERE user_id=? AND event_id=?", (uid, stage_id)).fetchone():
                        continue
                marker, reward = catch_wallet_action(wallet, action)
                wallet["gems"] += reward
                db.execute("INSERT INTO catch_wallet_events VALUES (?, ?)", (uid, stage_id or eid))
            db.execute("INSERT INTO catch_wallets VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET data=excluded.data", (uid, json.dumps(wallet)))
        return web.json_response({"wallet": wallet})
    except (ValueError, TypeError, AttributeError):
        raise web.HTTPBadRequest(text="Invalid store request")


async def alien_game(request):
    return web.FileResponse(ROOT / "alien.html")


async def alien_score(request):
    try:
        body = await request.json()
        uid, name = telegram_user(body.get("initData", ""))
        score = body.get("score")
        if type(score) is not int or not 0 <= score <= 1000000000:
            raise ValueError("Invalid score")
    except (ValueError, TypeError, AttributeError):
        raise web.HTTPBadRequest(text="Invalid score request")
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("INSERT INTO alien_scores VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, score=MAX(alien_scores.score, excluded.score)", (uid, name, score))
    return web.json_response({"ok": True})


async def alien_ranking(request):
    with closing(sqlite3.connect(DB)) as db, db:
        rows = db.execute("SELECT name, score FROM alien_scores ORDER BY score DESC, user_id ASC LIMIT 100").fetchall()
    return web.json_response({"players": [{"name": n, "score": v} for n, v in rows]})


async def no_stale_pages(request, response):
    # Telegram keeps old copies of the games unless told to check for a new one every time.
    response.headers["Cache-Control"] = "no-store" if request.path.startswith("/api/") else "no-cache"


def make_app():
    initialize()
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS catch_wallets (user_id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS catch_wallet_events (user_id INTEGER NOT NULL, event_id TEXT NOT NULL, PRIMARY KEY(user_id, event_id))")
        db.execute("CREATE TABLE IF NOT EXISTS catch_skins (user_id INTEGER PRIMARY KEY, ball INTEGER NOT NULL, road INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS catch_scores (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, score INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS alien_scores (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, score INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS tile_scores (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, score INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS profiles (user_id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS profile_events (user_id INTEGER NOT NULL, event_id TEXT NOT NULL, PRIMARY KEY(user_id, event_id))")
    app = web.Application(client_max_size=32768)
    app.on_response_prepare.append(no_stale_pages)
    app.add_routes([web.get("/", index), web.get("/stack", stack_game), web.get("/2048", tile_game), web.get("/catchup", catch_game), web.get("/alien", alien_game), web.post("/api/alien/score", alien_score), web.get("/api/alien/leaderboard", alien_ranking),
                    web.post("/api/catchup/store", catch_store), web.post("/api/catchup/skins", catch_skins), web.post("/api/catchup/score", catch_score), web.get("/api/catchup/leaderboard", catch_ranking),
                    web.post("/api/2048/score", tile_score), web.get("/api/2048/leaderboard", tile_ranking), web.post("/api/score", submit), web.get("/api/leaderboard", ranking), web.post("/api/profile", profile_sync)])
    club = checkers.setup(app, DB, telegram_user, ROOT / "shashka.html")
    battleship.setup(app, DB, telegram_user, ROOT / "dengiz.html")
    soztop.setup(app, DB, telegram_user, ROOT / "soztop.html", club.pay)
    skanvord.setup(app, DB, telegram_user, ROOT)
    juftlik.setup(app, DB, telegram_user, ROOT / "juftlik.html")
    return app


if __name__ == "__main__":
    web.run_app(make_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))



