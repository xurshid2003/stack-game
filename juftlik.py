"""Juftini top: a memory game, 30 levels that get harder, and after them an endless pyramid.

A card must open at once, so the phone gets the cards when a game starts and plays by itself. The server deals the
cards, plays the same game again from the list of opened cards, and only then pays. rand() and the rules in flip()
and floor_cards() are the same in juftlik.html: change both.
In a level a picture is shape * 3 + colour, so pictures of one shape look alike. BOMB is a bomb card.
"""
import base64
import json
import secrets
import sqlite3
import time
from contextlib import closing
from functools import lru_cache

from aiohttp import web

BOMB = -1
SHAPES = 12
# columns, rows, cards in a set, bombs, shapes in use (fewer = more look-alikes), misses between swaps (0 = none),
# seconds, how long a miss stays open (ms; a tap on the next card closes it sooner).
# The seconds come from a model of a player who remembers 12 cards, 3 seconds for a move in level 1 and 2.2 in level 30.
LEVELS = [
    (4, 4, 2, 0, 12, 0, 39, 900), (4, 5, 2, 0, 12, 0, 48, 850), (4, 6, 2, 0, 12, 0, 59, 800),
    (4, 6, 2, 0, 6, 0, 58, 800), (5, 6, 2, 2, 8, 0, 84, 800), (5, 6, 2, 0, 8, 0, 72, 750),
    (5, 6, 2, 2, 7, 0, 82, 750), (5, 6, 2, 0, 8, 3, 73, 750), (6, 6, 2, 2, 9, 0, 94, 700),
    (5, 6, 3, 0, 5, 0, 93, 750), (6, 6, 2, 2, 8, 3, 93, 700), (6, 6, 2, 4, 6, 0, 102, 700),
    (6, 6, 2, 0, 6, 2, 83, 700), (6, 6, 2, 4, 6, 3, 100, 700), (6, 6, 3, 3, 5, 0, 129, 700),
    (6, 7, 2, 2, 7, 0, 103, 650), (6, 7, 2, 4, 7, 3, 110, 650), (6, 7, 2, 2, 7, 2, 101, 650),
    (6, 7, 2, 6, 6, 2, 118, 650), (6, 7, 3, 3, 5, 3, 154, 650), (6, 8, 2, 2, 8, 0, 113, 600),
    (6, 8, 2, 4, 8, 3, 119, 600), (6, 8, 2, 4, 8, 2, 117, 600), (6, 8, 2, 6, 7, 2, 125, 600),
    (6, 8, 3, 3, 5, 3, 182, 600), (6, 8, 2, 4, 8, 2, 113, 550), (6, 8, 2, 6, 7, 2, 119, 550),
    (6, 8, 3, 6, 5, 2, 176, 550), (6, 8, 2, 8, 7, 1, 125, 500), (6, 8, 3, 6, 5, 1, 174, 500),
]
BOMB_TIME = 8                   # seconds a bomb takes
STAR_PAY = 10                   # for every new star of a level
STARS = (0.15, 0.3)             # part of the time that must be left for the 2nd and the 3rd star
RESCUE_PRICE, RESCUE_TIME = 15, 30
FASTEST = 70                    # ms; nobody opens cards quicker than this
# The pyramid: the size of every floor from the top down. The last one repeats without end.
PYRAMID = (6, 8, 10, 12, 14, 16, 18, 20, 24, 28, 34, 40, 50, 60, 76, 90, 110, 130, 160, 200)
PYRAMID_AFTER = 0               # levels to win before the pyramid opens; 0 = open for everyone, 30 = after the last level
PAIRS_FOR_COIN = 5              # so many pairs of the pyramid pay 1
PAIRS_A_SECOND = 4              # more than this is not a person
PRICES = {"set": (0, 200, 350, 500), "theme": (0, 100, 150, 200, 300, 400)}
RNG = secrets.SystemRandom()
M = 0xFFFFFFFF


def rand(seed):
    """mulberry32: the same numbers as in juftlik.html."""
    def step(n):
        nonlocal seed
        seed = (seed + 0x6D2B79F5) & M
        t = ((seed ^ seed >> 15) * (1 | seed)) & M
        t = ((t + ((t ^ t >> 7) * (61 | t) & M)) & M) ^ t
        return ((t ^ t >> 14) & M) % n
    return step


# ---- rules of a level
def deal(no, rng=RNG):
    cols, rows, group, bombs, shapes = LEVELS[no - 1][:5]
    count = (cols * rows - bombs) // group
    if shapes == SHAPES:
        faces = [s * 3 + rng.randrange(3) for s in rng.sample(range(SHAPES), count)]
    else:       # every shape gets one colour, then a second one, then a third: as many look-alikes as possible
        colours = {s: rng.sample(range(3), 3) for s in rng.sample(range(SHAPES), shapes)}
        faces = [s * 3 + colours[s][i] for i in range(3) for s in colours][:count]
    cards = faces * group + [BOMB] * bombs
    rng.shuffle(cards)
    return {"id": rng.randrange(1 << 40), "no": no, "cards": cards, "seed": rng.randrange(1 << 32), "rescue": False, "dealt": time.time(), "win": None}


def begin(g):
    return {"cards": list(g["cards"]), "gone": set(), "open": [], "misses": 0, "row": 0, "pot": 0, "bombs": 0, "won": False, "rand": rand(g["seed"])}


def flip(no, s, cell):
    """Opens one card and says what happened."""
    group, swap, cards = LEVELS[no - 1][2], LEVELS[no - 1][5], s["cards"]
    s["open"].append(cell)
    kind = "open"
    if cards[cell] == BOMB:
        s["gone"].add(cell)
        s["bombs"] += 1
        s["row"], s["open"], kind = 0, [], "bomb"
    elif cards[cell] != cards[s["open"][0]]:
        s["misses"] += 1
        s["row"], s["open"], kind = 0, [], "miss"
        shut = [i for i in range(len(cards)) if i not in s["gone"]]
        if swap and s["misses"] % swap == 0 and len(shut) > 3:
            a = shut.pop(s["rand"](len(shut)))
            b = shut[s["rand"](len(shut))]
            cards[a], cards[b] = cards[b], cards[a]
    elif len(s["open"]) == group:
        s["row"] += 1
        s["pot"] += min(s["row"], 3)      # sets found in a row are worth more
        s["gone"].update(s["open"])
        s["open"], kind = [], "match"
    s["won"] = all(f == BOMB or i in s["gone"] for i, f in enumerate(cards))
    return kind


def replay(g, log):
    """The game from the list of opened cards, or None if it breaks the rules."""
    s = begin(g)
    for cell in log:
        if type(cell) is not int or not 0 <= cell < len(s["cards"]) or cell in s["gone"] or cell in s["open"] or s["won"]:
            return None
        flip(g["no"], s, cell)
    return s if s["won"] else None


def stars(left, rescue):
    n = 1 + sum(left >= x for x in STARS)
    return min(n, 2) if rescue else n


# ---- the pyramid
def floor_size(floor):
    return PYRAMID[min(floor, len(PYRAMID)) - 1]


@lru_cache(maxsize=32)
def floor_cards(seed, floor):
    """A picture here is shape * 8 + colour, 48 shapes from all the sets. Any two cards with one picture are a pair."""
    n, step = floor_size(floor) ** 2, rand(seed)
    kinds, shapes, pool = 16 + 2 * min(floor, len(PYRAMID)), list(range(48)), []
    while len(pool) < kinds:
        shape, colours = shapes.pop(step(len(shapes))), list(range(8))
        for _ in range(3):
            pool.append(shape * 8 + colours.pop(step(len(colours))))
    cards = [pool[i // 2 % kinds] for i in range(n)]
    for i in range(n - 1, 0, -1):
        j = step(i + 1)
        cards[i], cards[j] = cards[j], cards[i]
    return cards


class Juftlik:
    def __init__(self, db, auth):
        self.db, self.auth = db, auth
        with closing(sqlite3.connect(db)) as con, con:
            con.execute("CREATE TABLE IF NOT EXISTS juftlik_games (user_id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
            con.execute("CREATE TABLE IF NOT EXISTS juftlik_players (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, stars INTEGER NOT NULL, data TEXT NOT NULL)")
            con.execute("CREATE TABLE IF NOT EXISTS juftlik_pyramid (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, floor INTEGER NOT NULL, pairs INTEGER NOT NULL, seed INTEGER NOT NULL, gone BLOB NOT NULL, time REAL NOT NULL)")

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
        g = json.loads(row[0]) if row else None
        return g if g and "seed" in g else None         # games of the first version had moves

    @staticmethod
    def store(con, uid, g):
        con.execute("INSERT OR REPLACE INTO juftlik_games VALUES (?, ?)", (uid, json.dumps(g)))

    @staticmethod
    def pyramid(con, uid):
        """floor, pairs, seed, opened cards (one bit each), time of the last visit"""
        row = con.execute("SELECT floor, pairs, seed, gone, time FROM juftlik_pyramid WHERE user_id=?", (uid,)).fetchone()
        return list(row) if row else None

    def answer(self, con, uid, **more):
        p, tower = self.player(con, uid), self.pyramid(con, uid)
        return web.json_response(dict(more, money=self.wallet(con, uid)["money"], stars=p["stars"], owned=p["owned"], on=p["on"], last=len(LEVELS), after=PYRAMID_AFTER,
                                      floor=tower[0] if tower else 1, pairs=tower[1] if tower else 0))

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
        with closing(sqlite3.connect(self.db)) as con:
            return self.answer(con, uid)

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
            cols, rows, group, bombs, _, swap, sec, show = LEVELS[no - 1]
            return self.answer(con, uid, game={"id": g["id"], "no": no, "cards": g["cards"], "seed": g["seed"], "cols": cols, "rows": rows, "group": group, "bombs": bombs, "swap": swap, "time": sec, "show": show})

    async def finish(self, request):
        """A won level: log = the opened cards in order, ms = the time it took."""
        body, uid, name = await self.read(request)
        log, ms = body.get("log"), body.get("ms")
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            g = self.current(con, uid, body)
            if g["win"]:                        # the answer was lost on the way: say it again, pay once
                return self.answer(con, uid, win=g["win"])
            if type(ms) is not int or not isinstance(log, list) or not len(g["cards"]) // 2 <= len(log) <= 5000:
                raise web.HTTPBadRequest(text="Invalid game")
            s, total = replay(g, log), LEVELS[g["no"] - 1][6] + (RESCUE_TIME if g["rescue"] else 0)
            if not s or not (len(log) - 1) * FASTEST <= ms <= (time.time() - g["dealt"]) * 1000 + 2000:
                raise web.HTTPBadRequest(text="Invalid game")
            left = total - ms / 1000 - s["bombs"] * BOMB_TIME
            if left < -1:
                raise web.HTTPBadRequest(text="Too late")
            g["win"] = self.win(con, uid, name, g["no"], stars(left / LEVELS[g["no"] - 1][6], g["rescue"]), s["pot"])
            self.store(con, uid, g)
            return self.answer(con, uid, win=g["win"])

    def win(self, con, uid, name, no, got, pot):
        """The money of the sets is paid for the first win of a level, later only new stars are paid."""
        p, i = self.player(con, uid), no - 1
        first = i == len(p["stars"])
        old = 0 if first else p["stars"][i]
        pays = {"stars": got, "pot": pot if first else 0, "bonus": STAR_PAY * max(0, got - old), "first": first}
        if first:
            p["stars"].append(got)
        else:
            p["stars"][i] = max(old, got)
        self.keep(con, uid, name, p)
        self.pay(con, uid, pays["pot"] + pays["bonus"])
        return pays

    async def rescue(self, request):
        """More time after a defeat, once in a game."""
        body, uid, _ = await self.read(request)
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            g, error = self.current(con, uid, body), None
            if g["win"]:
                error = "used"
            elif not g["rescue"]:               # asked twice after a lost answer: paid once
                if self.wallet(con, uid)["money"] < RESCUE_PRICE:
                    error = "money"
                else:
                    self.pay(con, uid, -RESCUE_PRICE)
                    g["rescue"] = True
                    self.store(con, uid, g)
            return self.answer(con, uid, error=error)

    # ---- the pyramid
    @staticmethod
    def tower(t):
        n = floor_size(t[0])
        return {"floor": t[0], "size": n, "next": [floor_size(t[0] + i) for i in (1, 2, 3)], "seed": t[2], "gone": base64.b64encode(t[3]).decode(), "pairs": t[1]}

    def climb(self, con, uid):
        if len(self.player(con, uid)["stars"]) < PYRAMID_AFTER:
            raise web.HTTPForbidden(text="The pyramid is closed")
        t = self.pyramid(con, uid)
        return t or [1, 0, RNG.randrange(1 << 32), bytes(floor_size(1) ** 2 // 8 + 1), time.time()]

    @staticmethod
    def save(con, uid, name, t):
        con.execute("INSERT OR REPLACE INTO juftlik_pyramid VALUES (?, ?, ?, ?, ?, ?, ?)", (uid, name, *t))

    async def tower_open(self, request):
        _, uid, name = await self.read(request)
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            t = self.climb(con, uid)
            self.save(con, uid, name, t)
            return self.answer(con, uid, tower=self.tower(t))

    async def tower_pairs(self, request):
        """Found pairs [a, b, a, b, ...]. Pairs that were counted before are skipped, so a list may be sent again."""
        body, uid, name = await self.read(request)
        found, now = body.get("found"), time.time()
        if not isinstance(found, list) or len(found) % 2 or len(found) > 4000:
            raise web.HTTPBadRequest(text="Invalid pairs")
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            t = self.climb(con, uid)
            if t[2] != body.get("seed"):        # another floor by now: the phone takes the new one
                return self.answer(con, uid, tower=self.tower(t), done=False)
            cards, gone, new = floor_cards(t[2], t[0]), bytearray(t[3]), 0
            for a, b in zip(found[::2], found[1::2]):
                if type(a) is not int or type(b) is not int or not 0 <= a < len(cards) or not 0 <= b < len(cards) or a == b or cards[a] != cards[b]:
                    raise web.HTTPBadRequest(text="Not a pair")
                bits = [gone[x >> 3] >> (x & 7) & 1 for x in (a, b)]
                if bits == [0, 0]:
                    gone[a >> 3] |= 1 << (a & 7)
                    gone[b >> 3] |= 1 << (b & 7)
                    new += 1
                elif bits != [1, 1]:
                    raise web.HTTPBadRequest(text="Not a pair")
            if new > (now - t[4]) * PAIRS_A_SECOND + 5:
                raise web.HTTPTooManyRequests(text="Too fast")
            coins = (t[1] + new) // PAIRS_FOR_COIN - t[1] // PAIRS_FOR_COIN
            done = sum(bin(x).count("1") for x in gone) == len(cards)
            bonus = floor_size(t[0]) if done else 0
            t[1], t[3], t[4] = t[1] + new, bytes(gone), now if new else t[4]
            if done:
                t[0], t[2] = t[0] + 1, RNG.randrange(1 << 32)
                t[3] = bytes(floor_size(t[0]) ** 2 // 8 + 1)
            if coins + bonus:
                self.pay(con, uid, coins + bonus)
            self.save(con, uid, name, t)
            return self.answer(con, uid, tower=self.tower(t) if done else None, done=done, coins=coins, bonus=bonus)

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
            deep = con.execute("SELECT name, pairs, floor FROM juftlik_pyramid WHERE pairs>0 ORDER BY floor DESC, pairs DESC, user_id LIMIT 100").fetchall()
        return web.json_response({"players": [{"name": n, "score": s} for n, s in rows], "pyramid": [{"name": n, "score": s, "floor": f} for n, s, f in deep]})


def setup(app, db, auth, page):
    """Call after checkers.setup: the money table is created there."""
    game = Juftlik(db, auth)

    async def html(request):
        return web.FileResponse(page)

    app.add_routes([web.get("/juftlik", html), web.get("/api/juftlik/leaderboard", game.ranking)])
    app.add_routes([web.post("/api/juftlik/" + f.__name__, f) for f in (game.state, game.start, game.finish, game.rescue, game.tower_open, game.tower_pairs, game.shop)])
    return game
