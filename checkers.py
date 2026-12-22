"""Shashka: Russian draughts rules, online rooms and ratings.

Board: list of 64 cells, row 0 at the top. 1 white man, 2 white king, -1 black man, -2 black king.
White starts at the bottom and moves first. A move is the list of squares the piece visits.
"""
import asyncio
import hashlib
import json
import os
import random
import sqlite3
import time
from contextlib import closing
from urllib.parse import parse_qsl

import aiohttp
from aiohttp import WSMsgType, web

DIAGONALS = ((-1, -1), (-1, 1), (1, -1), (1, 1))
CLAIM_AFTER = 90          # seconds the opponent must be offline before a win can be claimed
QUIET_LIMIT = 30          # plies with kings only and no captures: draw
RATED_FROM = 8            # shorter games do not change the rating
KEEP_ROOMS = 7 * 86400
REWARDS = (10, 15, 20)    # game money for beating the computer: easy, medium, hard
PRICES = (0,) + (100,) * 5 + (250,) * 5 + (500,) * 5   # skin 0 is free; boards and pieces cost the same
STICKERS = 12             # how many stickers shashka.html draws
CHAT_KEEP = 40
VOICE_PACKET = 640        # bytes: 40 ms of speech, 16 kHz, 8-bit mu-law
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
BOT_USERNAME = os.environ.get("BOT_USERNAME", "Fox_games_uz_bot")


# ---------------------------------------------------------------- rules
def start_board():
    b = [0] * 64
    for s in range(64):
        r, c = divmod(s, 8)
        if (r + c) % 2:
            b[s] = -1 if r < 3 else 1 if r > 4 else 0
    return b


def crowned(piece, s):
    return piece * 2 if (piece == 1 and s < 8) or (piece == -1 and s > 55) else piece


def jumps(b, s, piece, taken):
    """Single jumps from s as (victim, landing). Captured pieces stay on the board until the move ends."""
    out = []
    side = 1 if piece > 0 else -1
    r0, c0 = divmod(s, 8)
    for dr, dc in DIAGONALS:
        r, c = r0 + dr, c0 + dc
        if abs(piece) == 2:
            while 0 <= r < 8 and 0 <= c < 8 and b[r * 8 + c] == 0:
                r, c = r + dr, c + dc
        if not (0 <= r < 8 and 0 <= c < 8):
            continue
        victim = r * 8 + c
        if b[victim] * side >= 0 or victim in taken:
            continue
        r, c = r + dr, c + dc
        while 0 <= r < 8 and 0 <= c < 8 and b[r * 8 + c] == 0:
            out.append((victim, r * 8 + c))
            if abs(piece) == 1:
                break
            r, c = r + dr, c + dc
    return out


def chains(b, s, piece, path, taken, out):
    options = jumps(b, s, piece, taken)
    if not options:
        if taken:
            out.append((path, taken))
        return
    for victim in dict.fromkeys(v for v, _ in options):
        landings = [l for v, l in options if v == victim]
        now = taken + [victim]
        # a king must stop where it can go on capturing, if there is such a square
        going_on = [l for l in landings if jumps(b, l, crowned(piece, l), now)]
        for l in going_on or landings:
            chains(b, l, crowned(piece, l), path + [l], now, out)


def legal(b, side):
    out = []
    for s in range(64):
        if b[s] * side > 0:
            piece, b[s] = b[s], 0
            chains(b, s, piece, [s], [], out)
            b[s] = piece
    if out:
        return out
    for s in range(64):
        piece = b[s]
        if piece * side <= 0:
            continue
        r0, c0 = divmod(s, 8)
        for dr, dc in DIAGONALS:
            if abs(piece) == 1 and dr != -side:
                continue
            r, c = r0 + dr, c0 + dc
            while 0 <= r < 8 and 0 <= c < 8 and b[r * 8 + c] == 0:
                out.append(([s, r * 8 + c], []))
                if abs(piece) == 1:
                    break
                r, c = r + dr, c + dc
    return out


def play(b, move):
    path, taken = move
    piece = b[path[0]]
    b[path[0]] = 0
    for s in path[1:]:
        piece = crowned(piece, s)
    for s in taken:
        b[s] = 0
    b[path[-1]] = piece


def photo_of(init_data):
    """Profile picture from Telegram's signed data. Call only after the data has been checked."""
    try:
        url = json.loads(dict(parse_qsl(init_data))["user"]).get("photo_url")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return url if isinstance(url, str) and url.startswith("https://") and len(url) < 400 else None


def beat_computer(win):
    """Replays a finished game against the computer: every move must be legal and the player must win."""
    moves, me = win.get("moves"), win.get("me")
    if me not in (1, -1) or not isinstance(moves, list) or not 1 <= len(moves) <= 400:
        return False
    b, side = start_board(), 1
    for path in moves:
        move = next((m for m in legal(b, side) if m[0] == path), None)
        if not move:
            return False
        play(b, move)
        side = -side
    return side == -me and not legal(b, side)


# ---------------------------------------------------------------- rooms
def new_game(room):
    room.update(board=start_board(), turn=1, n=0, last=[], quiet=0, seen={}, result=None, reason="",
                draw=None, rematch=[], delta=None)


def make_move(room, path):
    """Plays a move if it is legal and sets the result when the game ends."""
    b, side = room["board"], room["turn"]
    move = next((m for m in legal(b, side) if m[0] == path), None)
    if not move:
        return False
    quiet = abs(b[path[0]]) == 2 and not move[1]
    play(b, move)
    room["turn"], room["last"], room["draw"] = -side, path, None
    room["n"] += 1
    if quiet:
        room["quiet"] += 1
    else:
        room["quiet"], room["seen"] = 0, {}
    key = "".join("bm.wk"[(v + 2)] if v else "." for v in b) + str(-side)
    room["seen"][key] = room["seen"].get(key, 0) + 1
    if not legal(b, -side):
        room["result"], room["reason"] = side, "win"
    elif room["seen"][key] >= 3:
        room["result"], room["reason"] = 0, "repeat"
    elif room["quiet"] >= QUIET_LIMIT:
        room["result"], room["reason"] = 0, "quiet"
    return True


class Club:
    """Rooms for two with chat, voice and ratings. battleship.py builds on the same class."""
    prefix = "checkers_"     # database tables of this game
    page = "shashka"
    invited = {"uz": ("{} shashka o‘yiningizga qo‘shildi!", "O‘yinga qaytish"),
               "ru": ("{} присоединился к твоей партии в шашки!", "Вернуться в игру"),
               "en": ("{} joined your checkers game!", "Back to the game")}

    def q(self, sql):
        return sql.replace("checkers_", self.prefix)

    def allowed(self, uid, kind, m):
        return True

    def after(self, room):
        """Called after every change of a room; a computer opponent moves from here."""

    def __init__(self, db, auth):
        self.db, self.auth = db, auth
        self.rooms = {}      # code -> room
        self.sockets = {}    # code -> {uid: set of sockets}
        self.away = {}       # (code, uid) -> when the player went offline
        self.boot = time.time()
        self.jobs = set()
        self.busy = set()    # sockets that are still sending the previous piece of speech
        with closing(sqlite3.connect(db)) as con, con:
            con.execute(self.q("CREATE TABLE IF NOT EXISTS checkers_rooms (code TEXT PRIMARY KEY, u1 INTEGER NOT NULL, u2 INTEGER, done INTEGER NOT NULL, updated REAL NOT NULL, data TEXT NOT NULL)"))
            con.execute(self.q("CREATE TABLE IF NOT EXISTS checkers_ratings (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, rating INTEGER NOT NULL, wins INTEGER NOT NULL, losses INTEGER NOT NULL, draws INTEGER NOT NULL)"))
            con.execute("CREATE TABLE IF NOT EXISTS checkers_wallets (user_id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
            con.execute("CREATE TABLE IF NOT EXISTS checkers_wins (user_id INTEGER NOT NULL, game TEXT NOT NULL, PRIMARY KEY(user_id, game))")

    # ---- storage
    def save(self, room):
        p = room["players"]
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute(self.q("INSERT OR REPLACE INTO checkers_rooms VALUES (?, ?, ?, ?, ?, ?)"),
                        (room["code"], p[0]["id"], p[1]["id"] if len(p) > 1 else None, int(room["result"] is not None), time.time(), json.dumps(room)))

    def room(self, code):
        if code not in self.rooms:
            with closing(sqlite3.connect(self.db)) as con:
                row = con.execute(self.q("SELECT data FROM checkers_rooms WHERE code=?"), (code,)).fetchone()
            if not row:
                return None
            self.rooms[code] = json.loads(row[0])
        return self.rooms[code]

    def unfinished(self, uid):
        with closing(sqlite3.connect(self.db)) as con:
            row = con.execute(self.q("SELECT code, u2 FROM checkers_rooms WHERE done=0 AND (u1=? OR u2=?) AND updated>? ORDER BY u2 IS NULL, updated DESC LIMIT 1"),
                              (uid, uid, time.time() - KEEP_ROOMS)).fetchone()
        return row

    def info(self, player):
        """What the other player may see: picture, rating and game money."""
        with closing(sqlite3.connect(self.db)) as con:
            r = con.execute(self.q("SELECT rating, wins, losses, draws FROM checkers_ratings WHERE user_id=?"), (player["id"],)).fetchone() or (1000, 0, 0, 0)
            w = con.execute("SELECT data FROM checkers_wallets WHERE user_id=?", (player["id"],)).fetchone()
        return {"name": player["name"], "photo": player.get("photo"), "rating": r[0], "wins": r[1], "losses": r[2], "draws": r[3],
                "money": json.loads(w[0])["money"] if w else 0}

    def create(self, uid, name, lang, photo, m):
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute(self.q("DELETE FROM checkers_rooms WHERE updated<?"), (time.time() - KEEP_ROOMS,))
            waiting = con.execute(self.q("SELECT code FROM checkers_rooms WHERE u1=? AND u2 IS NULL"), (uid,)).fetchone()
        for code in [c for c in self.rooms if not self.sockets.get(c)]:
            del self.rooms[code]
        if waiting:
            return self.room(waiting[0])
        code = "".join(random.SystemRandom().choice(ALPHABET) for _ in range(6))
        room = {"code": code, "players": [{"id": uid, "name": name, "lang": lang, "photo": photo}], "white": random.randrange(2)}
        new_game(room)
        self.rooms[code] = room
        self.save(room)
        return room

    # ---- ratings
    def settle(self, room):
        """Elo rating. Beating the same friend again and again brings less and less."""
        if room["n"] < RATED_FROM:
            return
        p = room["players"]
        score = 0.5 if room["result"] == 0 else 1.0 if self.color(room, 0) == room["result"] else 0.0
        with closing(sqlite3.connect(self.db)) as con, con:
            old = []
            for q in p:
                row = con.execute(self.q("SELECT rating FROM checkers_ratings WHERE user_id=?"), (q["id"],)).fetchone()
                old.append(row[0] if row else 1000)
            gain = round(32 * (score - 1 / (1 + 10 ** ((old[1] - old[0]) / 400))))
            room["delta"] = [gain, -gain]
            for i, q in enumerate(p):
                s = score if i == 0 else 1 - score
                new = max(100, old[i] + room["delta"][i])
                con.execute(self.q("INSERT INTO checkers_ratings VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, rating=excluded.rating, wins=wins+excluded.wins, losses=losses+excluded.losses, draws=draws+excluded.draws"),
                            (q["id"], q["name"], new, int(s == 1), int(s == 0), int(s == 0.5)))

    def pay(self, uid, amount):
        """Game money is shared by all the games of this server."""
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT data FROM checkers_wallets WHERE user_id=?", (uid,)).fetchone()
            w = json.loads(row[0]) if row else {"money": 0, "owned": {"board": [0], "piece": [0]}, "on": {"board": 0, "piece": 0}}
            w["money"] += amount
            con.execute("INSERT OR REPLACE INTO checkers_wallets VALUES (?, ?)", (uid, json.dumps(w)))

    def finish(self, room, result, reason):
        room["result"], room["reason"], room["draw"] = result, reason, None
        self.settle(room)

    # ---- players
    @staticmethod
    def seat(room, uid):
        return next((i for i, p in enumerate(room["players"]) if p["id"] == uid), None)

    @staticmethod
    def color(room, seat):
        return 1 if seat == room["white"] else -1

    def online(self, room, seat):
        p = room["players"]
        return seat < len(p) and bool(self.sockets.get(room["code"], {}).get(p[seat]["id"]))

    def offline_for(self, room, seat):
        if self.online(room, seat):
            return 0
        return int(time.time() - self.away.get((room["code"], room["players"][seat]["id"]), self.boot))

    def view(self, room, seat):
        out = {k: room[k] for k in ("code", "board", "turn", "n", "last", "result", "reason")}
        me, foe = room["players"][seat], room["players"][1 - seat] if len(room["players"]) > 1 else None
        out.update(t="state", you=self.color(room, seat), me=self.info(me), foe=foe and self.info(foe),
                   away=self.offline_for(room, 1 - seat) if foe else 0, foeOnline=self.online(room, 1 - seat),
                   claimAfter=CLAIM_AFTER, draw=None if room["draw"] is None else "me" if room["draw"] == seat else "foe",
                   rematch=["me" if s == seat else "foe" for s in room["rematch"]],
                   delta=room["delta"][seat] if room["delta"] else None)
        return out

    async def tell(self, room):
        for uid, group in list(self.sockets.get(room["code"], {}).items()):
            message = self.view(room, self.seat(room, uid))
            for ws in list(group):
                try:
                    await ws.send_json(message)
                except (ConnectionError, RuntimeError):
                    pass

    def others(self, room, uid):
        return [ws for u, group in self.sockets.get(room["code"], {}).items() if u != uid for ws in group]

    async def pass_on(self, room, uid, message):
        for ws in self.others(room, uid):
            try:
                await ws.send_json(message)
            except (ConnectionError, RuntimeError):
                pass

    def say(self, room, seat, m):
        """Adds a chat message; returns it, or None when it is empty or wrong."""
        sticker, text = m.get("sticker"), m.get("text")
        if type(sticker) is int and 0 <= sticker < STICKERS:
            line = {"seat": seat, "sticker": sticker}
        elif isinstance(text, str) and "".join(c for c in text if c.isprintable()).strip():
            line = {"seat": seat, "text": "".join(c for c in text if c.isprintable() or c == "\u200d").strip()[:200]}
        else:
            return None
        room["chat"] = (room.get("chat", []) + [line])[-CHAT_KEEP:]
        return line

    def speech(self, room, uid, data):
        """Passes speech on. A slow connection skips pieces instead of falling behind."""
        for ws in self.others(room, uid):
            if ws in self.busy:
                continue
            self.busy.add(ws)

            async def send(ws=ws):
                try:
                    await ws.send_bytes(data)
                except (ConnectionError, RuntimeError):
                    pass
                finally:
                    self.busy.discard(ws)
            job = asyncio.create_task(send())
            self.jobs.add(job)
            job.add_done_callback(self.jobs.discard)

    def notify(self, room, seat, guest):
        """The host may have closed the game while waiting: call them back through the bot."""
        token, domain = os.environ.get("BOT_TOKEN"), os.environ.get("RAILWAY_PUBLIC_DOMAIN")
        if not token or not domain:
            return
        p = room["players"][seat]
        text, button = self.invited.get(p.get("lang"), self.invited["en"])
        body = {"chat_id": p["id"], "text": text.format(guest), "reply_markup": {"inline_keyboard": [[
            {"text": button, "web_app": {"url": f"https://{domain}/{self.page}?room={room['code']}"}}]]}}

        async def send():
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
                    await s.post(f"https://api.telegram.org/bot{token}/sendMessage", json=body)
            except Exception:
                pass  # the friend is already in the room; a missing message must not break the game
        job = asyncio.create_task(send())
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)

    # ---- connection
    async def socket(self, request):
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=8192, compress=False)
        await ws.prepare(request)
        uid = name = room = photo = None
        lang = "en"
        said, heard = [], []     # times of the latest messages and pieces of speech, against flooding

        def often(times, limit, seconds):
            now = time.monotonic()
            times[:] = [t for t in times if now - t < seconds]
            times.append(now)
            return len(times) > limit

        def leave():
            if not room:
                return
            group = self.sockets.get(room["code"], {})
            if uid in group:
                group[uid].discard(ws)
                if not group[uid]:
                    del group[uid]
                    self.away[(room["code"], uid)] = time.time()
            if not group:
                self.sockets.pop(room["code"], None)

        async def enter(target):
            nonlocal room
            if room and room is not target:
                old = room
                leave()
                room = None
                await self.tell(old)
            room = target
            self.sockets.setdefault(room["code"], {}).setdefault(uid, set()).add(ws)
            self.away.pop((room["code"], uid), None)
            player = room["players"][self.seat(room, uid)]
            player["name"], player["photo"] = name, photo
            seat = self.seat(room, uid)
            await ws.send_json({"t": "chat", "code": room["code"], "log": [dict(c, me=c["seat"] == seat) for c in room.get("chat", [])]})
            await self.tell(room)

        try:
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    if room and len(msg.data) == VOICE_PACKET and not often(heard, 60, 2):
                        self.speech(room, uid, msg.data)
                    continue
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    m = json.loads(msg.data)
                    kind = m.get("t")
                except (ValueError, AttributeError):
                    continue
                if kind == "ping":
                    await ws.send_json({"t": "pong"})
                    continue
                if kind == "hello":
                    try:
                        uid, name = self.auth(str(m.get("initData", "")))
                    except web.HTTPException:
                        await ws.send_json({"t": "error", "code": "auth"})
                        break
                    photo = photo_of(str(m.get("initData", "")))
                    lang = m.get("lang") if m.get("lang") in ("uz", "ru", "en") else "en"
                    last = self.unfinished(uid)
                    await ws.send_json({"t": "hello", "resume": last and {"room": last[0], "waiting": last[1] is None}, "bot": BOT_USERNAME,
                                        "me": self.info({"id": uid, "name": name, "photo": photo})})
                    continue
                if uid is None:
                    continue
                if kind in ("create", "find", "join"):
                    if not self.allowed(uid, kind, m):
                        await ws.send_json({"t": "error", "code": "auth"})
                        continue
                    target = self.room(str(m.get("room", "")).strip().upper()[:12]) if kind == "join" else self.create(uid, name, lang, photo, m)
                    if not target:
                        await ws.send_json({"t": "error", "code": "missing"})
                        continue
                    if self.seat(target, uid) is None:
                        if len(target["players"]) > 1:
                            await ws.send_json({"t": "error", "code": "full"})
                            continue
                        target["players"].append({"id": uid, "name": name, "lang": lang, "photo": photo})
                        self.save(target)
                        if not self.online(target, 0):
                            self.notify(target, 0, name)
                    await enter(target)
                    self.after(target)
                elif room:
                    if kind == "leave":
                        old = room
                        leave()
                        room = None
                        if len(old["players"]) == 1:
                            self.rooms.pop(old["code"], None)
                            with closing(sqlite3.connect(self.db)) as con, con:
                                con.execute(self.q("DELETE FROM checkers_rooms WHERE code=?"), (old["code"],))
                        else:
                            await self.tell(old)
                    elif kind == "say":
                        line = None if len(room["players"]) < 2 or often(said, 6, 5) else self.say(room, self.seat(room, uid), m)
                        if line:
                            self.save(room)
                            await ws.send_json(dict(line, t="say", me=True))
                            await self.pass_on(room, uid, dict(line, t="say", me=False))
                    elif kind == "mic":
                        await self.pass_on(room, uid, {"t": "mic", "on": m.get("on") is True})
                    elif self.act(room, uid, kind, m):
                        self.save(room)
                        await self.tell(room)
                        self.after(room)
                    else:
                        await ws.send_json(self.view(room, self.seat(room, uid)))
        finally:
            leave()
            if room:
                await self.tell(room)
        return ws

    def act(self, room, uid, kind, m):
        """Applies a game action. Returns False when it is not allowed now."""
        if len(room["players"]) < 2:
            return False
        seat = self.seat(room, uid)
        mine = self.color(room, seat)
        if room["result"] is not None:
            if kind != "rematch" or seat in room["rematch"]:
                return False
            room["rematch"].append(seat)
            if len(room["rematch"]) == 2:
                room["white"] = 1 - room["white"]
                new_game(room)
            return True
        if kind == "move":
            path = m.get("path")
            if room["turn"] != mine or m.get("n") != room["n"] or not isinstance(path, list) or not make_move(room, path):
                return False
            if room["result"] is not None:
                self.settle(room)
            return True
        if kind == "resign":
            self.finish(room, -mine, "resign")
            return True
        if kind == "draw":
            if room["draw"] == seat:
                return False
            if room["draw"] is None:
                room["draw"] = seat
            else:
                self.finish(room, 0, "agreed")
            return True
        if kind == "nodraw" and room["draw"] == 1 - seat:
            room["draw"] = None
            return True
        if kind == "claim" and self.offline_for(room, 1 - seat) >= CLAIM_AFTER:
            self.finish(room, mine, "left")
            return True
        return False

    async def wallet(self, request):
        """Game money and skins: pays for wins, then buys or puts on one skin."""
        try:
            body = await request.json()
            uid, name = self.auth(str(body.get("initData", "")))
            wins, kind, skin, action = body.get("wins", []), body.get("kind"), body.get("skin"), body.get("action")
            if not isinstance(wins, list) or len(wins) > 5:
                raise ValueError("Invalid wins")
            if action is not None and (action not in ("buy", "wear") or kind not in ("board", "piece") or type(skin) is not int or not 0 <= skin < len(PRICES)):
                raise ValueError("Invalid skin")
            paid = [(hashlib.sha256(json.dumps([w["me"], w["moves"]]).encode()).hexdigest(), REWARDS[w["level"]]) for w in wins
                    if isinstance(w, dict) and type(w.get("level")) is int and 0 <= w["level"] < 3 and beat_computer(w)]
        except (ValueError, TypeError, AttributeError):
            raise web.HTTPBadRequest(text="Invalid wallet request")
        error = None
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT data FROM checkers_wallets WHERE user_id=?", (uid,)).fetchone()
            w = json.loads(row[0]) if row else {"money": 0, "owned": {"board": [0], "piece": [0]}, "on": {"board": 0, "piece": 0}}
            for game, reward in paid:
                # the same game is paid once, however many times it is sent
                w["money"] += reward * con.execute("INSERT OR IGNORE INTO checkers_wins VALUES (?, ?)", (uid, game)).rowcount
            if action:
                owned = w["owned"][kind]
                if skin not in owned:
                    if action == "wear":
                        error = "locked"
                    elif w["money"] < PRICES[skin]:
                        error = "money"
                    else:
                        w["money"] -= PRICES[skin]
                        owned.append(skin)
                if not error:
                    w["on"][kind] = skin
            con.execute("INSERT OR REPLACE INTO checkers_wallets VALUES (?, ?)", (uid, json.dumps(w)))
        return web.json_response({"wallet": w, "error": error, "me": self.info({"id": uid, "name": name, "photo": photo_of(body["initData"])})})

    async def ranking(self, request):
        with closing(sqlite3.connect(self.db)) as con:
            rows = con.execute(self.q("SELECT name, rating, wins, losses, draws FROM checkers_ratings ORDER BY rating DESC, wins DESC, user_id LIMIT 100")).fetchall()
        return web.json_response({"players": [dict(zip(("name", "rating", "wins", "losses", "draws"), r)) for r in rows]})


def setup(app, db, auth, page):
    club = Club(db, auth)

    async def game(request):
        return web.FileResponse(page)

    app.add_routes([web.get("/shashka", game), web.get("/api/shashka/ws", club.socket), web.get("/api/shashka/leaderboard", club.ranking), web.post("/api/shashka/wallet", club.wallet)])
    return club
