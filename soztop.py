"""So'z top: guess the Uzbek word of five letters in six tries.

The word stays on the server until the game is over, so results cannot be made up on the phone.
O‘, G‘, Sh and Ch are single letters of the Uzbek alphabet and take one square each.
Inside the program they are written as ö, ğ, w and c.
"""
import datetime
import hashlib
import hmac
import json
import os
import random
import sqlite3
from contextlib import closing

from aiohttp import web

import checkers

TRIES = 6
LETTERS = "abdefghijklmnopqrstuvxyzöğwc"
VOWELS = set("aeiouö")
DAILY_PAY = 10                              # game money for the word of the day, the same money as in Shashka
FIRST_DAY = datetime.date(2026, 12, 22)     # the day before word number 1
UZT = datetime.timezone(datetime.timedelta(hours=5))

# New words go at the end of the list. A word that is not five letters long stops the server from starting.
WORDS = """
kitob qalam bahor qovun gilos limon banan bodom piyoz sabzi karam guruch palov manti somsa sho‘rva qatiq shakar qahva
tovoq qoshiq pichoq qozon devor hovli kalit gilam divan lampa radio jiyan kelin kuyov erkak inson qo‘shni shahar bozor
do‘kon bekat vagon daryo o‘rmon sohil vodiy buloq hovuz osmon quyosh bulut shamol bo‘ron tuman tutun temir oltin kumush
olmos chinor terak ildiz novda mushuk sigir tovuq xo‘roz o‘rdak kurka qarg‘a tulki quyon baliq pashsha chivin kiyik akula
quloq burun bo‘yin yelka yurak tizza suyak qorin jigar tomoq tovon bilak do‘ppi tufli kamar sumka chopon ro‘mol sirg‘a
palto kiyim paxta tugma qizil yashil sariq pushti katta kichik qisqa sekin yangi issiq sovuq kuchli aqlli yaxshi yomon
shirin achchiq to‘liq yopiq botir jasur bugun oqshom hafta ustoz oshpaz cho‘pon askar hakim bilim savol javob ertak maqol
teatr doira dutor qo‘shiq sport kurash g‘olib medal jamoa sevgi hayot kulgi salom vatan sovg‘a tuhfa hisob raqam yetti
o‘ttiz ellik surat qog‘oz xabar ruchka chiroq ko‘zgu soqol bolta bolg‘a arqon savat xalta beshik ko‘rpa to‘shak sovun
sochiq taroq robot ekran qalin yupqa chiziq nuqta doska halol sodiq safar holva kabob norin halim zarur foyda zarar imkon
qaror yutuq tarix saroy podsho qilich qo‘shin avlod amaki
"""


def pack(word):
    for a, b in (("o‘", "ö"), ("g‘", "ğ"), ("sh", "w"), ("ch", "c")):
        word = word.replace(a, b)
    return word


ANSWERS = [pack(w) for w in WORDS.split()]
for _w in ANSWERS:
    if len(_w) != 5 or set(_w) - set(LETTERS):
        raise ValueError("So'z top: wrong word " + _w)
if len(set(ANSWERS)) != len(ANSWERS):
    raise ValueError("So'z top: a word is repeated")


def today():
    """Number of the daily word. A new one comes at midnight in Tashkent."""
    return (datetime.datetime.now(UZT).date() - FIRST_DAY).days


def word_of(no):
    """Every word is used once before any word comes again.

    The code is public, so the order depends on the secret bot token: nobody can work out the coming words.
    """
    turn, place = divmod(no - 1, len(ANSWERS))
    order = ANSWERS[:]
    secret = hmac.new(os.environ.get("BOT_TOKEN", "").encode(), f"soztop-{turn}".encode(), hashlib.sha256).hexdigest()
    random.Random(secret).shuffle(order)
    return order[place]


def marks(word, guess):
    """2 right place, 1 another place, 0 not in the word (or no more of this letter)."""
    out = [2 if a == b else 0 for a, b in zip(word, guess)]
    left = [a for a, m in zip(word, out) if not m]
    for i, c in enumerate(guess):
        if not out[i] and c in left:
            out[i] = 1
            left.remove(c)
    return "".join(map(str, out))


def view(game):
    if not game:
        return None
    rows = game["rows"]
    won = bool(rows) and rows[-1] == game["word"]
    over = won or len(rows) >= TRIES
    return {"no": game["no"], "rows": [[g, marks(game["word"], g)] for g in rows], "over": over, "won": won,
            "answer": game["word"] if over else None}


class SozTop:
    def __init__(self, db, auth, pay):
        self.db, self.auth, self.pay = db, auth, pay
        with closing(sqlite3.connect(db)) as con, con:
            con.execute("CREATE TABLE IF NOT EXISTS soztop_games (user_id INTEGER NOT NULL, mode TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(user_id, mode))")
            con.execute("CREATE TABLE IF NOT EXISTS soztop_stats (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, points INTEGER NOT NULL, played INTEGER NOT NULL, wins INTEGER NOT NULL, streak INTEGER NOT NULL, best INTEGER NOT NULL, last INTEGER NOT NULL)")

    # ---- storage; every function gets an open connection
    @staticmethod
    def load(con, uid, mode):
        row = con.execute("SELECT data FROM soztop_games WHERE user_id=? AND mode=?", (uid, mode)).fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def store(con, uid, mode, game):
        con.execute("INSERT OR REPLACE INTO soztop_games VALUES (?, ?, ?)", (uid, mode, json.dumps(game)))

    def daily(self, con, uid):
        no, game = today(), self.load(con, uid, "daily")
        return game if game and game["no"] == no else {"no": no, "word": word_of(no), "rows": []}

    @staticmethod
    def stats(con, uid):
        r = con.execute("SELECT points, played, wins, streak, best, last FROM soztop_stats WHERE user_id=?", (uid,)).fetchone() or (0,) * 6
        s = dict(zip(("points", "played", "wins", "streak", "best"), r))
        if r[5] < today() - 1:       # a missed day ends the streak
            s["streak"] = 0
        return s

    def record(self, con, uid, name, no, won, tries):
        """The word of the day is over: 6 points for the first try, 1 for the last."""
        s = self.stats(con, uid)
        streak = s["streak"] + 1 if won else 0
        con.execute("INSERT OR REPLACE INTO soztop_stats VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (uid, name, s["points"] + (TRIES + 1 - tries if won else 0), s["played"] + 1, s["wins"] + won, streak, max(s["best"], streak), no))

    def answer(self, con, uid, **more):
        now = datetime.datetime.now(UZT)
        midnight = datetime.datetime.combine(now.date() + datetime.timedelta(days=1), datetime.time(), UZT)
        return web.json_response(dict(more, daily=view(self.daily(con, uid)), practice=view(self.load(con, uid, "practice")),
                                      stats=self.stats(con, uid), next=int((midnight - now).total_seconds()) + 1, bot=checkers.BOT_USERNAME))

    # ---- requests
    async def read(self, request):
        try:
            body = await request.json()
            uid, name = self.auth(str(body.get("initData", "")))
        except (ValueError, TypeError, AttributeError):
            raise web.HTTPBadRequest(text="Invalid request")
        return body, uid, name

    async def state(self, request):
        _, uid, _ = await self.read(request)
        with closing(sqlite3.connect(self.db)) as con:
            return self.answer(con, uid)

    async def practice(self, request):
        """A new practice word; an unfinished one stays."""
        _, uid, _ = await self.read(request)
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            game = self.load(con, uid, "practice")
            if not game or view(game)["over"]:
                # the word of the day must not be given away here
                avoid = {word_of(today()), game and game["word"]}
                word = random.SystemRandom().choice([w for w in ANSWERS if w not in avoid])
                self.store(con, uid, "practice", {"no": game["no"] + 1 if game else 1, "word": word, "rows": []})
            return self.answer(con, uid)

    async def guess(self, request):
        body, uid, name = await self.read(request)
        mode, word = body.get("mode"), body.get("word")
        if mode not in ("daily", "practice") or not isinstance(word, str) or len(word) != 5 or set(word) - set(LETTERS) or not set(word) & VOWELS:
            raise web.HTTPBadRequest(text="Invalid word")
        paid = 0
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            game = self.daily(con, uid) if mode == "daily" else self.load(con, uid, mode)
            # a repeated or late request changes nothing and only gets the current state
            if game and body.get("no") == game["no"] and body.get("row") == len(game["rows"]) and not view(game)["over"]:
                game["rows"].append(word)
                self.store(con, uid, mode, game)
                now = view(game)
                if mode == "daily" and now["over"]:
                    self.record(con, uid, name, game["no"], now["won"], len(game["rows"]))
                    paid = DAILY_PAY if now["won"] else 0
            reply = self.answer(con, uid, pay=paid)
        if paid:
            self.pay(uid, paid)
        return reply

    async def ranking(self, request):
        with closing(sqlite3.connect(self.db)) as con:
            rows = con.execute("SELECT name, points, wins FROM soztop_stats WHERE points>0 ORDER BY points DESC, wins DESC, user_id LIMIT 100").fetchall()
        return web.json_response({"players": [dict(zip(("name", "score", "wins"), r)) for r in rows]})


def setup(app, db, auth, page, pay):
    game = SozTop(db, auth, pay)

    async def html(request):
        return web.FileResponse(page)

    app.add_routes([web.get("/soztop", html), web.post("/api/soztop/state", game.state), web.post("/api/soztop/guess", game.guess),
                    web.post("/api/soztop/practice", game.practice), web.get("/api/soztop/leaderboard", game.ranking)])
    return game
