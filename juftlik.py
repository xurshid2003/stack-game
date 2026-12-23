"""Juftini top: a memory game, 30 levels that get harder.

The cards stay on the server: the phone learns a picture only when its card is opened, and the bonuses are paid here.
A picture is shape * 3 + colour, so pictures of one shape look alike. BOMB is a bomb card.
"""
import json
import secrets
import sqlite3
import time
from contextlib import closing

from aiohttp import web

BOMB = -1
SHAPES = 12
# columns, rows, cards in a set, bombs, shapes in use (fewer = more look-alikes), misses between swaps (0 = none),
# seconds for one move (0 = no clock), how long a miss stays open (ms), moves.
# The moves were chosen by playing every level thousands of times with a model of a player who remembers 12 cards.
LEVELS = [
    (4, 4, 2, 0, 12, 0, 0, 900, 13), (4, 5, 2, 0, 12, 0, 0, 850, 16), (4, 6, 2, 0, 12, 0, 0, 800, 20),
    (4, 6, 2, 0, 6, 0, 0, 800, 20), (5, 6, 2, 2, 8, 0, 0, 800, 29), (5, 6, 2, 0, 8, 0, 4.4, 750, 25),
    (5, 6, 2, 2, 7, 0, 4.2, 750, 29), (5, 6, 2, 0, 8, 3, 4.2, 750, 26), (6, 6, 2, 2, 9, 0, 4.0, 700, 34),
    (5, 6, 3, 0, 5, 0, 5.0, 750, 26),
    (6, 6, 2, 2, 8, 3, 4.0, 700, 34), (6, 6, 2, 4, 6, 0, 3.9, 700, 38), (6, 6, 2, 0, 6, 2, 3.9, 700, 31),
    (6, 6, 2, 4, 6, 3, 3.8, 700, 38), (6, 6, 3, 3, 5, 0, 4.8, 700, 38),
    (6, 7, 2, 2, 7, 0, 3.8, 650, 40), (6, 7, 2, 4, 7, 3, 3.7, 650, 43), (6, 7, 2, 2, 7, 2, 3.7, 650, 40),
    (6, 7, 2, 6, 6, 2, 3.6, 650, 47), (6, 7, 3, 3, 5, 3, 4.6, 650, 48),
    (6, 8, 2, 2, 8, 0, 3.6, 600, 46), (6, 8, 2, 4, 8, 3, 3.5, 600, 49), (6, 8, 2, 4, 8, 2, 3.5, 600, 49),
    (6, 8, 2, 6, 7, 2, 3.4, 600, 53), (6, 8, 3, 3, 5, 3, 4.4, 600, 60),
    (6, 8, 2, 4, 8, 2, 3.3, 550, 49), (6, 8, 2, 6, 7, 2, 3.2, 550, 52), (6, 8, 3, 6, 5, 2, 4.2, 550, 60),
    (6, 8, 2, 8, 7, 1, 3.1, 500, 56), (6, 8, 3, 6, 5, 1, 4.0, 500, 61),
]
BOMB_COST = 2                   # moves a bomb burns, besides the move itself
STAR_PAY = 10                   # for every new star of a level
STARS = (0.12, 0.25)            # part of the moves that must be left for the 2nd and the 3rd star
PEEK_PRICE = 10                 # shows all the cards for a moment
RESCUE_PRICE, RESCUE_MOVES, RESCUE_TIME = 15, 6, 30
GRACE = 1.5                     # seconds forgiven for a slow connection
PRICES = {"set": (0, 200, 350, 500), "theme": (0, 100, 150, 200, 300, 400)}
RNG = secrets.SystemRandom()


# ---- rules; a game is a plain dict, stored as JSON
def deal(no, rng=RNG):
    cols, rows, group, bombs, shapes, _, sec, _, moves = LEVELS[no - 1]
    count = (cols * rows - bombs) // group
    if shapes == SHAPES:
        faces = [s * 3 + rng.randrange(3) for s in rng.sample(range(SHAPES), count)]
    else:       # every shape gets one colour, then a second one, then a third: as many look-alikes as possible
        colours = {s: rng.sample(range(3), 3) for s in rng.sample(range(SHAPES), shapes)}
        faces = [s * 3 + colours[s][i] for i in range(3) for s in colours][:count]
    cards = faces * group + [BOMB] * bombs
    rng.shuffle(cards)
    return {"id": rng.randrange(1 << 40), "no": no, "cards": cards, "gone": [], "open": [], "used": 0, "limit": moves, "misses": 0, "row": 0, "pot": 0,
            "time": round(moves * sec), "end": 0, "state": "play", "peek": False, "rescue": False, "n": 0, "event": None}


def flip(g, cell, now, rng=RNG):
    """Opens one card. Returns what happened."""
    group, swap = LEVELS[g["no"] - 1][2], LEVELS[g["no"] - 1][5]
    if g["time"] and not g["end"]:
        g["end"] = now + g["time"]
    face = g["cards"][cell]
    g["open"].append(cell)
    e = {"cell": cell, "face": face, "kind": "open", "cells": list(g["open"]), "swap": None, "pay": 0}
    if face == BOMB:
        g["gone"].append(cell)
        g["used"] += 1 + BOMB_COST
        g["row"], g["open"], e["kind"] = 0, [], "bomb"
    elif face != g["cards"][g["open"][0]]:
        g["used"] += 1
        g["misses"] += 1
        g["row"], g["open"], e["kind"] = 0, [], "miss"
        shut = [i for i in range(len(g["cards"])) if i not in g["gone"]]
        if swap and g["misses"] % swap == 0 and len(shut) > 3:
            a, b = e["swap"] = rng.sample(shut, 2)
            g["cards"][a], g["cards"][b] = g["cards"][b], g["cards"][a]
    elif len(g["open"]) == group:
        g["used"] += 1
        g["row"] += 1
        e["pay"] = min(g["row"], 3)      # sets found in a row are worth more
        g["pot"] += e["pay"]
        g["gone"] += g["open"]
        g["open"], e["kind"] = [], "match"
    if all(f == BOMB or i in g["gone"] for i, f in enumerate(g["cards"])):
        g["state"] = "won"
    elif g["used"] >= g["limit"]:
        g["state"], g["open"] = "lost", []
    return e


def late(g, now):
    return g["state"] == "play" and g["end"] and now > g["end"] + GRACE


def stars(g):
    left = (g["limit"] - g["used"]) / g["limit"]
    n = 1 + sum(left >= x for x in STARS)
    return min(n, 2) if g["peek"] or g["rescue"] else n


def view(g, now):
    """What the player may see."""
    cols, rows, group, bombs, _, swap, _, show, _ = LEVELS[g["no"] - 1]
    return {"id": g["id"], "no": g["no"], "last": len(LEVELS), "cols": cols, "rows": rows, "group": group, "bombs": bombs, "swap": swap, "show": show,
            "gone": {i: g["cards"][i] for i in g["gone"]}, "open": {i: g["cards"][i] for i in g["open"]}, "moves": max(0, g["limit"] - g["used"]),
            "time": g["time"], "left": max(0, g["end"] - now) if g["end"] else g["time"], "started": bool(g["end"]), "state": g["state"], "pot": g["pot"], "row": g["row"],
            "peek": g["peek"], "rescue": g["rescue"], "n": g["n"]}


class Juftlik:
    def __init__(self, db, auth):
        self.db, self.auth = db, auth
        with closing(sqlite3.connect(db)) as con, con:
            con.execute("CREATE TABLE IF NOT EXISTS juftlik_games (user_id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
            con.execute("CREATE TABLE IF NOT EXISTS juftlik_players (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, stars INTEGER NOT NULL, data TEXT NOT NULL)")

    # ---- storage; every function gets an open connection
    @staticmethod
    def wallet(con, uid):
        """The game money of Shashka, Dengiz jangi, So'z top and Skanvord."""
        row = con.execute("SELECT data FROM checkers_wallets WHERE user_id=?", (uid,)).fetchone()
        return json.loads(row[0]) if row else {"money": 0, "owned": {"board": [0], "piece": [0]}, "on": {"board": 0, "piece": 0}}

    def pay(self, con, uid, amount):
        w = self.wallet(con, uid)
        w["money"] += amount
        con.execute("INSERT OR REPLACE INTO checkers_wallets VALUES (?, ?)", (uid, json.dumps(w)))

    @staticmethod
    def player(con, uid):
        row = con.execute("SELECT data FROM juftlik_players WHERE user_id=?", (uid,)).fetchone()
        return json.loads(row[0]) if row else {"stars": [], "owned": {"set": [0], "theme": [0]}, "on": {"set": 0, "theme": 0}}

    @staticmethod
    def keep(con, uid, name, p):
        con.execute("INSERT OR REPLACE INTO juftlik_players VALUES (?, ?, ?, ?)", (uid, name, sum(p["stars"]), json.dumps(p)))

    @staticmethod
    def game(con, uid):
        row = con.execute("SELECT data FROM juftlik_games WHERE user_id=?", (uid,)).fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def store(con, uid, g):
        con.execute("INSERT OR REPLACE INTO juftlik_games VALUES (?, ?)", (uid, json.dumps(g)))

    def answer(self, con, uid, g=None, **more):
        p = self.player(con, uid)
        if g:
            more["game"] = view(g, time.time())
        return web.json_response(dict(more, money=self.wallet(con, uid)["money"], stars=p["stars"], owned=p["owned"], on=p["on"], last=len(LEVELS)))

    # ---- requests
    async def read(self, request):
        try:
            body = await request.json()
            uid, name = self.auth(str(body.get("initData", "")))
        except (ValueError, TypeError, AttributeError):
            raise web.HTTPBadRequest(text="Invalid request")
        return body, uid, name

    def current(self, con, uid, body):
        g = self.game(con, uid)
        if not g or g["id"] != body.get("id"):
            raise web.HTTPConflict(text="Another game is open")
        return g

    async def state(self, request):
        _, uid, _ = await self.read(request)
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            g = self.game(con, uid)
            if g and late(g, time.time()):
                g["state"], g["open"] = "lost", []
                self.store(con, uid, g)
            return self.answer(con, uid, g if g and g["state"] == "play" and g["n"] else None)

    async def start(self, request):
        body, uid, _ = await self.read(request)
        no = body.get("no")
        if type(no) is not int or not 1 <= no <= len(LEVELS):
            raise web.HTTPBadRequest(text="Invalid level")
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            if no > len(self.player(con, uid)["stars"]) + 1:
                raise web.HTTPForbidden(text="The level is closed")
            g = deal(no)
            self.store(con, uid, g)
            return self.answer(con, uid, g)

    async def flip(self, request):
        body, uid, name = await self.read(request)
        cell, n = body.get("cell"), body.get("n")
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            g, now = self.current(con, uid, body), time.time()
            if g["n"] and n == g["n"] - 1 and g["event"] and g["event"]["cell"] == cell:   # the answer was lost on the way: say it again
                return self.answer(con, uid, g, event=g["event"])
            if type(cell) is not int or not 0 <= cell < len(g["cards"]):
                raise web.HTTPBadRequest(text="Invalid card")
            if n != g["n"] or g["state"] != "play" or cell in g["gone"] or cell in g["open"]:
                return self.answer(con, uid, g, event=None)
            if late(g, now):
                g["state"], g["open"] = "lost", []
                self.store(con, uid, g)
                return self.answer(con, uid, g, event=None)
            e = flip(g, cell, now)
            g["n"] += 1
            if g["state"] == "won":
                e["win"] = self.win(con, uid, name, g)
            g["event"] = e
            self.store(con, uid, g)
            return self.answer(con, uid, g, event=e)

    def win(self, con, uid, name, g):
        """The money of the sets is paid for the first win of a level, later only new stars are paid."""
        p, got, i = self.player(con, uid), stars(g), g["no"] - 1
        first = i == len(p["stars"])
        old = 0 if first else p["stars"][i]
        pays = {"stars": got, "pot": g["pot"] if first else 0, "bonus": STAR_PAY * max(0, got - old), "first": first}
        if first:
            p["stars"].append(got)
        else:
            p["stars"][i] = max(old, got)
        self.keep(con, uid, name, p)
        self.pay(con, uid, pays["pot"] + pays["bonus"])
        return pays

    async def timeup(self, request):
        """The clock of the phone has run out."""
        body, uid, _ = await self.read(request)
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            g = self.current(con, uid, body)
            if g["state"] == "play" and g["end"] and time.time() >= g["end"] - 0.5:
                g["state"], g["open"] = "lost", []
                self.store(con, uid, g)
            return self.answer(con, uid, g)

    async def help(self, request):
        """peek: all the cards for a moment. rescue: more moves and time after a defeat. Each once in a game."""
        body, uid, _ = await self.read(request)
        kind = body.get("kind")
        if kind not in ("peek", "rescue"):
            raise web.HTTPBadRequest(text="Invalid help")
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            g, now = self.current(con, uid, body), time.time()
            price, more = PEEK_PRICE if kind == "peek" else RESCUE_PRICE, {}
            if g[kind] or late(g, now) or g["state"] != ("play" if kind == "peek" else "lost"):
                more["error"] = "used"
            elif self.wallet(con, uid)["money"] < price:
                more["error"] = "money"
            else:
                self.pay(con, uid, -price)
                g[kind] = True
                if kind == "peek":
                    more["cards"] = g["cards"]
                else:
                    g["state"] = "play"
                    g["limit"] = max(g["limit"], g["used"]) + RESCUE_MOVES
                    if g["end"]:
                        g["end"] = max(g["end"], now) + RESCUE_TIME
                self.store(con, uid, g)
            return self.answer(con, uid, g, **more)

    async def shop(self, request):
        """Buys a set of pictures or a theme, or puts on one that is already owned."""
        body, uid, name = await self.read(request)
        kind, item = body.get("kind"), body.get("item")
        if kind not in ("set", "theme") or type(item) is not int or not 0 <= item < len(PRICES[kind]):
            raise web.HTTPBadRequest(text="Invalid item")
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            p, error = self.player(con, uid), None
            if item not in p["owned"][kind]:
                if body.get("buy") is not True:
                    error = "locked"
                elif self.wallet(con, uid)["money"] < PRICES[kind][item]:
                    error = "money"
                else:
                    self.pay(con, uid, -PRICES[kind][item])
                    p["owned"][kind].append(item)
            if not error:
                p["on"][kind] = item
                self.keep(con, uid, name, p)
            return self.answer(con, uid, error=error)

    async def ranking(self, request):
        with closing(sqlite3.connect(self.db)) as con:
            rows = con.execute("SELECT name, stars FROM juftlik_players WHERE stars>0 ORDER BY stars DESC, user_id LIMIT 100").fetchall()
        return web.json_response({"players": [{"name": n, "score": s} for n, s in rows]})


def setup(app, db, auth, page):
    """Call after checkers.setup: the money table is created there."""
    game = Juftlik(db, auth)

    async def html(request):
        return web.FileResponse(page)

    app.add_routes([web.get("/juftlik", html), web.get("/api/juftlik/leaderboard", game.ranking)])
    app.add_routes([web.post("/api/juftlik/" + f.__name__, f) for f in (game.state, game.start, game.flip, game.timeup, game.help, game.shop)])
    return game
