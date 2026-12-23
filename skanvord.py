"""Skanvord: crosswords with the questions inside the grid, in Uzbek, Russian and English.

Levels come from skanvord_uz.json, skanvord_ru.json and skanvord_en.json (made by skanvord_make.py).
The phone gets the questions only: every word is checked here, and here the bonuses are paid.
A word in a level is [answer, question, row, column, down, question row, question column, question size, arrow].
"""
import json
import sqlite3
from contextlib import closing

from aiohttp import web

LANGS = ("uz", "ru", "en")
COMBO = 5                       # this many right words in a row, without a mistake...
COMBO_PAY = 5                   # ...pay this much extra
FINISH_PAY = 15                 # all the words of a level
CLEAN_PAY = 10                  # no mistakes and no hints in the level
HINT_PRICE = 3                  # opening one letter
PRICES = (0, 50, 100, 150, 200, 300, 400, 500)   # themes and letter skins cost the same


def word_pay(word):
    return 2 if len(word) < 5 else 3 if len(word) < 7 else 4


def cells(w):
    return [(w[2] + i, w[3]) if w[4] else (w[2], w[3] + i) for i in range(len(w[0]))]


class Skanvord:
    def __init__(self, db, auth, folder):
        self.db, self.auth = db, auth
        self.levels = {lang: json.loads((folder / f"skanvord_{lang}.json").read_text(encoding="utf-8")) for lang in LANGS}
        with closing(sqlite3.connect(db)) as con, con:
            con.execute("CREATE TABLE IF NOT EXISTS skanvord_games (user_id INTEGER NOT NULL, lang TEXT NOT NULL, no INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(user_id, lang, no))")
            con.execute("CREATE TABLE IF NOT EXISTS skanvord_players (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, words INTEGER NOT NULL, data TEXT NOT NULL)")

    # ---- storage; every function gets an open connection
    @staticmethod
    def wallet(con, uid):
        """The game money of Shashka, Dengiz jangi and So'z top."""
        row = con.execute("SELECT data FROM checkers_wallets WHERE user_id=?", (uid,)).fetchone()
        return json.loads(row[0]) if row else {"money": 0, "owned": {"board": [0], "piece": [0]}, "on": {"board": 0, "piece": 0}}

    def pay(self, con, uid, amount):
        w = self.wallet(con, uid)
        w["money"] += amount
        con.execute("INSERT OR REPLACE INTO checkers_wallets VALUES (?, ?)", (uid, json.dumps(w)))

    @staticmethod
    def player(con, uid):
        row = con.execute("SELECT words, data FROM skanvord_players WHERE user_id=?", (uid,)).fetchone()
        return dict(json.loads(row[1]), words=row[0]) if row else {"words": 0, "owned": {"theme": [0], "skin": [0]}, "on": {"theme": 0, "skin": 0}}

    @staticmethod
    def keep(con, uid, name, p):
        con.execute("INSERT OR REPLACE INTO skanvord_players VALUES (?, ?, ?, ?)", (uid, name, p["words"], json.dumps({"owned": p["owned"], "on": p["on"]})))

    @staticmethod
    def game(con, uid, lang, no):
        row = con.execute("SELECT data FROM skanvord_games WHERE user_id=? AND lang=? AND no=?", (uid, lang, no)).fetchone()
        return json.loads(row[0]) if row else {"solved": [], "hints": [], "row": 0, "misses": 0}

    def progress(self, con, uid, lang):
        """Solved words of every level."""
        done = {no: len(json.loads(data)["solved"]) for no, data in con.execute("SELECT no, data FROM skanvord_games WHERE user_id=? AND lang=?", (uid, lang))}
        return [[done.get(i, 0), len(level["words"])] for i, level in enumerate(self.levels[lang], 1)]

    def is_open(self, con, uid, lang, no):
        if no == 1:
            return True
        done, total = self.progress(con, uid, lang)[no - 2]
        return done == total

    def view(self, lang, no, game):
        """What the player may see: questions, solved words and letters opened by hints."""
        level, letters = self.levels[lang][no - 1], {}
        for i, w in enumerate(level["words"]):
            for (r, c), letter in zip(cells(w), w[0]):
                if i in game["solved"] or [r, c] in game["hints"]:
                    letters[f"{r},{c}"] = letter
        return {"lang": lang, "no": no, "last": len(self.levels[lang]), "rows": level["rows"], "cols": level["cols"], "letters": letters, "solved": game["solved"], "combo": game["row"] % COMBO,
                "words": [{"n": len(w[0]), "q": w[1], "r": w[2], "c": w[3], "d": w[4], "qr": w[5], "qc": w[6], "size": w[7], "a": w[8]} for w in level["words"]]}

    def answer(self, con, uid, **more):
        p = self.player(con, uid)
        return web.json_response(dict(more, money=self.wallet(con, uid)["money"], owned=p["owned"], on=p["on"], found=p["words"]))

    # ---- requests
    async def read(self, request):
        try:
            body = await request.json()
            uid, name = self.auth(str(body.get("initData", "")))
        except (ValueError, TypeError, AttributeError):
            raise web.HTTPBadRequest(text="Invalid request")
        return body, uid, name

    def place(self, body):
        lang, no = body.get("lang"), body.get("no")
        if lang not in LANGS or type(no) is not int or not 1 <= no <= len(self.levels[lang]):
            raise web.HTTPBadRequest(text="Invalid level")
        return lang, no

    async def state(self, request):
        body, uid, _ = await self.read(request)
        if body.get("lang") not in LANGS:
            raise web.HTTPBadRequest(text="Invalid language")
        with closing(sqlite3.connect(self.db)) as con:
            return self.answer(con, uid, levels=self.progress(con, uid, body["lang"]))

    async def level(self, request):
        body, uid, _ = await self.read(request)
        lang, no = self.place(body)
        with closing(sqlite3.connect(self.db)) as con:
            if not self.is_open(con, uid, lang, no):
                raise web.HTTPForbidden(text="The level is closed")
            return self.answer(con, uid, level=self.view(lang, no, self.game(con, uid, lang, no)))

    async def word(self, request):
        body, uid, name = await self.read(request)
        lang, no = self.place(body)
        words, i, text = self.levels[lang][no - 1]["words"], body.get("word"), body.get("text")
        if type(i) is not int or not 0 <= i < len(words) or not isinstance(text, str) or len(text) != len(words[i][0]):
            raise web.HTTPBadRequest(text="Invalid word")
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            if not self.is_open(con, uid, lang, no):
                raise web.HTTPForbidden(text="The level is closed")
            game, right, pays = self.game(con, uid, lang, no), text == words[i][0], {}
            if i not in game["solved"]:          # a word is paid once, however many times it is sent
                if right:
                    game["solved"].append(i)
                    game["row"] += 1
                    pays["word"] = word_pay(text)
                    if game["row"] % COMBO == 0:
                        pays["combo"] = COMBO_PAY
                    if len(game["solved"]) == len(words):
                        pays["finish"] = FINISH_PAY
                        if not game["misses"] and not game["hints"]:
                            pays["clean"] = CLEAN_PAY
                    self.pay(con, uid, sum(pays.values()))
                    p = self.player(con, uid)
                    p["words"] += 1
                    self.keep(con, uid, name, p)
                else:
                    game["row"] = 0
                    game["misses"] += 1
                con.execute("INSERT OR REPLACE INTO skanvord_games VALUES (?, ?, ?, ?)", (uid, lang, no, json.dumps(game)))
            return self.answer(con, uid, right=right, pays=pays, level=self.view(lang, no, game))

    async def hint(self, request):
        """Opens one letter for game money."""
        body, uid, _ = await self.read(request)
        lang, no = self.place(body)
        cell = body.get("cell")
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            if not self.is_open(con, uid, lang, no):
                raise web.HTTPForbidden(text="The level is closed")
            game = self.game(con, uid, lang, no)
            if not isinstance(cell, list) or len(cell) != 2 or any(type(x) is not int for x in cell) or tuple(cell) not in {p for w in self.levels[lang][no - 1]["words"] for p in cells(w)}:
                raise web.HTTPBadRequest(text="Invalid square")
            error = None
            if f"{cell[0]},{cell[1]}" not in self.view(lang, no, game)["letters"]:
                if self.wallet(con, uid)["money"] < HINT_PRICE:
                    error = "money"
                else:
                    self.pay(con, uid, -HINT_PRICE)
                    game["hints"].append(cell)
                    con.execute("INSERT OR REPLACE INTO skanvord_games VALUES (?, ?, ?, ?)", (uid, lang, no, json.dumps(game)))
            return self.answer(con, uid, error=error, level=self.view(lang, no, game))

    async def shop(self, request):
        """Buys a theme or a letter skin, or puts on one that is already owned."""
        body, uid, name = await self.read(request)
        kind, item = body.get("kind"), body.get("item")
        if kind not in ("theme", "skin") or type(item) is not int or not 0 <= item < len(PRICES):
            raise web.HTTPBadRequest(text="Invalid item")
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            p, error = self.player(con, uid), None
            if item not in p["owned"][kind]:
                if body.get("buy") is not True:
                    error = "locked"
                elif self.wallet(con, uid)["money"] < PRICES[item]:
                    error = "money"
                else:
                    self.pay(con, uid, -PRICES[item])
                    p["owned"][kind].append(item)
            if not error:
                p["on"][kind] = item
                self.keep(con, uid, name, p)
            return self.answer(con, uid, error=error)

    async def ranking(self, request):
        with closing(sqlite3.connect(self.db)) as con:
            rows = con.execute("SELECT name, words FROM skanvord_players WHERE words>0 ORDER BY words DESC, user_id LIMIT 100").fetchall()
        return web.json_response({"players": [{"name": n, "score": s} for n, s in rows]})


def setup(app, db, auth, folder):
    """Call after checkers.setup: the money table is created there."""
    game = Skanvord(db, auth, folder)

    async def html(request):
        return web.FileResponse(folder / "skanvord.html")

    app.add_routes([web.get("/skanvord", html), web.post("/api/skanvord/state", game.state), web.post("/api/skanvord/level", game.level),
                    web.post("/api/skanvord/word", game.word), web.post("/api/skanvord/hint", game.hint), web.post("/api/skanvord/shop", game.shop),
                    web.get("/api/skanvord/leaderboard", game.ranking)])
    return game
