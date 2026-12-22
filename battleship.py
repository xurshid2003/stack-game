"""Dengiz jangi: battleship for two on a 10x10 field.

Fleet: one ship of 4 cells, two of 3, three of 2, four of 1; ships never touch, not even by a corner.
A hit gives another shot. The server keeps both fleets and never sends hidden ships to the other player.
In the "arsenal" mode each player also has a radar, a rocket, two torpedoes and three mines.
"""
import asyncio
import hashlib
import random
import sqlite3
import time
from contextlib import closing

from aiohttp import web

import checkers

FLEET = [4, 3, 3, 2, 2, 2, 1, 1, 1, 1]
KIT = {"radar": 1, "rocket": 1, "torpedo": 2}
MINES = 3
IDLE_AFTER = 60           # seconds a random opponent may think before the win can be claimed
BOT_PAUSE = (1.0, 1.7)
BOT = -1                  # user id of the computer; guests get ids below it


# ---------------------------------------------------------------- rules
def near(cells):
    """The cells themselves and everything around them."""
    out = set()
    for c in cells:
        r0, c0 = divmod(c, 10)
        out |= {r * 10 + k for r in range(max(0, r0 - 1), min(10, r0 + 2)) for k in range(max(0, c0 - 1), min(10, c0 + 2))}
    return out


def cross(c):
    r, k = divmod(c, 10)
    return [c] + [x for x, ok in ((c - 10, r > 0), (c + 10, r < 9), (c - 1, k > 0), (c + 1, k < 9)) if ok]


def lines(length):
    """Every way to put a ship of this length on the field."""
    out = []
    for r in range(10):
        for c in range(11 - length):
            out.append([r * 10 + c + i for i in range(length)])
            if length > 1:
                out.append([(c + i) * 10 + r for i in range(length)])
    return out


LINES = {n: lines(n) for n in set(FLEET)}


def good_fleet(ships, mines, mode):
    try:
        ships = [sorted(s) for s in ships]
        if sorted(map(len, ships)) != sorted(FLEET) or any(type(c) is not int for s in ships for c in s) or any(s not in LINES[len(s)] for s in ships):
            return False
        taken = set()
        for s in ships:
            if near(s) & taken:
                return False
            taken |= set(s)
        want = MINES if mode == "arsenal" else 0
        return len(mines) == want == len(set(mines)) and all(type(c) is int and 0 <= c < 100 and c not in taken for c in mines)
    except (TypeError, KeyError):
        return False


def random_fleet(mode):
    while True:
        ships, taken = [], set()
        for n in FLEET:
            free = [s for s in LINES[n] if not near(s) & taken]
            if not free:
                break
            ships.append(random.choice(free))
            taken |= set(ships[-1])
        else:
            sea = [c for c in range(100) if c not in taken]
            return {"ships": ships, "mines": random.sample(sea, MINES) if mode == "arsenal" else []}


def new_battle(room):
    room.update(phase="place", fleets=[None, None], shots=[[""] * 100, [""] * 100], arms=[dict(KIT), dict(KIT)] if room["mode"] == "arsenal" else [{}, {}],
                scans=[[], []], turn=room["first"], bonus=None, n=0, event=None, result=None, reason="", rematch=[], delta=None, pay=0, draw=None, at=time.time())
    if room.get("bot") is not None:
        room["fleets"][1] = random_fleet(room["mode"])


def sunk(room, seat):
    shots = room["shots"][seat]
    return [s for s in room["fleets"][seat]["ships"] if all(shots[c] == "h" for c in s)]


def fire(room, seat, kind, at):
    """One action of the player whose turn it is. Returns False when it is not allowed.

    Marks on a field: m miss, h hit, x mine, a empty water around a sunk ship.
    """
    foe = 1 - seat
    fleet, shots, arms = room["fleets"][foe], room["shots"][foe], room["arms"][seat]
    if type(at) is not int or not 0 <= at < 100 or (kind != "shot" and arms.get(kind, 0) < 1):
        return False
    ship_cells = {c for s in fleet["ships"] for c in s}
    if kind == "radar":
        area = sorted(near([at]))
        room["scans"][seat].append({"area": area, "found": [c for c in area if c in ship_cells and not shots[c]]})
        arms["radar"] -= 1
        room["n"] += 1
        room["at"] = time.time()
        room["event"] = {"id": room["n"], "by": seat, "kind": kind, "at": at, "cells": [], "sunk": [], "again": True}
        return True
    path = {"shot": [at], "rocket": cross(at), "torpedo": [at // 10 * 10 + i for i in range(10)]}.get(kind)
    if not path or not any(not shots[c] for c in path) or (kind == "shot" and shots[at]):
        return False
    before, marks, hit, mine = sunk(room, foe), [], False, False
    for c in path:
        if shots[c]:
            continue
        shots[c] = "h" if c in ship_cells else "x" if c in fleet["mines"] else "m"
        marks.append([c, shots[c]])
        hit, mine = hit or shots[c] == "h", mine or shots[c] == "x"
        if kind == "torpedo" and shots[c] != "m":
            break
    now = [s for s in sunk(room, foe) if s not in before]
    for s in now:
        for c in near(s):
            shots[c] = shots[c] or "a"
    if kind != "shot":
        arms[kind] -= 1
    won = all(shots[c] == "h" for c in ship_cells)
    if mine:                 # a mine ends the turn and forgives the other player one miss
        room["turn"], room["bonus"] = foe, foe
    elif not hit:
        if room["bonus"] == seat:
            room["bonus"] = None
        else:
            room["turn"] = foe
    room["n"] += 1
    room["at"] = time.time()
    room["event"] = {"id": room["n"], "by": seat, "kind": kind, "at": at, "cells": marks, "sunk": now, "again": room["turn"] == seat}
    if won:
        room["result"], room["reason"] = 1 if seat == 0 else -1, "win"
    return True


# ---------------------------------------------------------------- computer
def bot_choice(room, seat):
    """Uses only what a player would see: marks, sunk ships and its own radar."""
    level, foe = room["bot"], 1 - seat
    shots, arms = room["shots"][foe], room["arms"][seat]
    down = sunk(room, foe)
    dead = {c for s in down for c in s}
    left = list(FLEET)
    for s in down:
        left.remove(len(s))
    wounded = {c for c in range(100) if shots[c] == "h" and c not in dead}
    free = [c for c in range(100) if not shots[c]]
    seen = [c for scan in room["scans"][seat] for c in scan["found"] if not shots[c]]
    if seen:
        return "shot", random.choice(seen)
    if level == 0:
        close = [c for w in wounded for c in cross(w)[1:] if not shots[c]]
        return "shot", random.choice(close or free)
    # a wounded ship is straight: nothing can stand at its corners
    corners = {c for w in wounded for c in near([w])} - {c for w in wounded for c in cross(w)}
    weight = [0.0] * 100
    # the hard computer hunts the largest ship first: small ones are found on the way
    hunt = [max(left)] if level == 2 and not wounded and max(left) > 1 else left
    for n in hunt:
        for s in LINES[n]:
            if any((shots[c] and c not in wounded) or c in corners for c in s):
                continue
            k = sum(c in wounded for c in s)
            if k or not wounded:
                for c in s:
                    weight[c] += 40.0 ** k
    if not wounded:
        if arms and random.random() < 0.25:
            kind = random.choice([k for k, v in arms.items() if v] or ["shot"])
            if kind == "torpedo":
                return kind, max(range(10), key=lambda r: sum(not shots[r * 10 + c] for c in range(10)) + random.random()) * 10
            if kind != "shot":
                return kind, max(free, key=lambda c: sum(weight[k] for k in cross(c) if not shots[k]) + random.random())
        if level == 1 and random.random() < 0.85:
            return "shot", random.choice(free)
    return "shot", max(free, key=lambda c: weight[c] + random.random())


# ---------------------------------------------------------------- rooms
class Fleet(checkers.Club):
    prefix = "sea_"
    page = "dengiz"
    invited = {"uz": ("{} dengiz jangiga qo‘shildi!", "Jangga qaytish"),
               "ru": ("{} вступил в морской бой!", "Вернуться в бой"),
               "en": ("{} joined your naval battle!", "Back to the battle")}

    def __init__(self, db, auth):
        super().__init__(db, lambda raw: self.guest(raw) if raw.startswith("guest:") else auth(raw))
        self.playing = set()     # rooms where the computer is moving now

    @staticmethod
    def guest(raw):
        """Outside Telegram one may only play the computer, without rating and money."""
        if not 14 <= len(raw) <= 80:
            raise web.HTTPUnauthorized()
        return BOT - 1 - int(hashlib.sha256(raw.encode()).hexdigest()[:12], 16), "Guest"

    def allowed(self, uid, kind, m):
        return uid > 0 or (kind == "create" and m.get("bot") is not None) or (kind == "join" and self.mine(uid, m))

    def mine(self, uid, m):
        room = self.room(str(m.get("room", ""))[:12])
        return bool(room) and self.seat(room, uid) is not None

    def drop(self, code):
        self.rooms.pop(code, None)
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute(self.q("DELETE FROM checkers_rooms WHERE code=?"), (code,))

    def create(self, uid, name, lang, photo, m):
        mode = "arsenal" if m.get("mode") == "arsenal" else "classic"
        bot = m.get("bot") if type(m.get("bot")) is int and 0 <= m["bot"] < 3 else None
        search = m.get("t") == "find"
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute(self.q("DELETE FROM checkers_rooms WHERE updated<?"), (time.time() - checkers.KEEP_ROOMS,))
            old = [r[0] for r in con.execute(self.q("SELECT code FROM checkers_rooms WHERE u1=? AND done=0 AND (u2 IS NULL OR u2=?)"), (uid, BOT))]
        for code in [c for c in self.rooms if not self.sockets.get(c)]:
            del self.rooms[code]
        if search:
            for room in self.rooms.values():
                if room.get("random") and room["mode"] == mode and len(room["players"]) == 1 and room["players"][0]["id"] != uid and self.online(room, 0):
                    return room
        for code in old:
            room = self.room(code)
            if bot is None and not search and room and len(room["players"]) == 1 and room["mode"] == mode and not room.get("random"):
                return room          # the invitation that has already been sent stays valid
            if bot is not None or not room or room.get("bot") is None:
                self.drop(code)
        code = "".join(random.SystemRandom().choice(checkers.ALPHABET) for _ in range(6))
        room = {"code": code, "mode": mode, "bot": bot, "random": search, "white": 0, "first": random.randrange(2),
                "players": [{"id": uid, "name": name, "lang": lang, "photo": photo}]}
        if bot is not None:
            room["players"].append({"id": BOT, "name": "Bot", "lang": lang, "photo": None})
        new_battle(room)
        self.rooms[code] = room
        self.save(room)
        return room

    def info(self, player):
        if player["id"] == BOT:
            return {"name": "", "photo": None, "bot": True, "rating": 0, "wins": 0, "losses": 0, "draws": 0, "money": 0}
        return super().info(player)

    def online(self, room, seat):
        return (seat < len(room["players"]) and room["players"][seat]["id"] == BOT) or super().online(room, seat)

    def settle(self, room):
        if room.get("bot") is None:
            super().settle(room)
        elif room["result"] == 1 and room["players"][0]["id"] > 0:
            room["pay"] = checkers.REWARDS[room["bot"]]
            self.pay(room["players"][0]["id"], room["pay"])

    def claim_in(self, room, seat):
        """Seconds until the win can be claimed, or None while the opponent is fine."""
        foe, waits = 1 - seat, []
        if len(room["players"]) < 2 or room["result"] is not None or room.get("bot") is not None:
            return None
        if not self.online(room, foe):
            waits.append(checkers.CLAIM_AFTER - self.offline_for(room, foe))
        blocks = room["fleets"][foe] is None and room["fleets"][seat] is not None if room["phase"] == "place" else room["turn"] == foe
        if room.get("random") and blocks:
            waits.append(IDLE_AFTER - (time.time() - room["at"]))
        return max(0, int(min(waits))) if waits else None

    def view(self, room, seat):
        foe, over = 1 - seat, room["result"] is not None
        out = {k: room[k] for k in ("code", "mode", "bot", "random", "phase", "n", "reason", "pay")}
        out.update(t="state", me=self.info(room["players"][seat]), foe=self.info(room["players"][foe]) if len(room["players"]) > 1 else None,
                   foeOnline=self.online(room, foe), claimIn=self.claim_in(room, seat), myTurn=room["turn"] == seat, bonus=room["bonus"] == seat,
                   result=None if not over else "win" if self.color(room, seat) == room["result"] else "lose",
                   ready=[room["fleets"][seat] is not None, room["fleets"][foe] is not None],
                   fleet=room["fleets"][seat], hits=room["shots"][seat], shots=room["shots"][foe], arms=room["arms"][seat],
                   scans=room["scans"][seat], sunk=sunk(room, foe) if room["fleets"][foe] else [], left=None,
                   rematch=["me" if s == seat else "foe" for s in room["rematch"]], delta=room["delta"][seat] if room["delta"] else None)
        if over:
            out["foeFleet"] = room["fleets"][foe]
        if room["event"]:
            out["event"] = dict(room["event"], by="me" if room["event"]["by"] == seat else "foe")
        return out

    def act(self, room, uid, kind, m):
        if len(room["players"]) < 2:
            return False
        seat = self.seat(room, uid)
        if room["result"] is not None:
            if kind != "rematch" or seat in room["rematch"]:
                return False
            room["rematch"].append(seat)
            if len(room["rematch"]) == 2 or room.get("bot") is not None:
                room["first"] = 1 - room["first"]
                new_battle(room)
            return True
        if kind == "ready" and room["phase"] == "place" and room["fleets"][seat] is None:
            ships, mines = m.get("ships"), m.get("mines")
            if not isinstance(ships, list) or not isinstance(mines, list) or not good_fleet(ships, mines, room["mode"]):
                return False
            room["fleets"][seat], room["at"] = {"ships": [sorted(s) for s in ships], "mines": mines}, time.time()
            if all(room["fleets"]):
                room["phase"] = "play"
            return True
        if kind == "fire" and room["phase"] == "play" and room["turn"] == seat and m.get("n") == room["n"]:
            if not fire(room, seat, str(m.get("kind")), m.get("at")):
                return False
            if room["result"] is not None:
                self.settle(room)
            return True
        if kind == "resign":
            self.finish(room, -self.color(room, seat), "resign")
            return True
        if kind == "claim" and self.claim_in(room, seat) == 0:
            self.finish(room, self.color(room, seat), "left")
            return True
        return False

    def after(self, room):
        if room.get("bot") is None or room["code"] in self.playing or not self.bot_turn(room):
            return
        self.playing.add(room["code"])
        job = asyncio.create_task(self.bot_play(room))
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)

    @staticmethod
    def bot_turn(room):
        return room["phase"] == "play" and room["result"] is None and room["turn"] == 1

    async def bot_play(self, room):
        try:
            while self.bot_turn(room):
                await asyncio.sleep(random.uniform(*BOT_PAUSE))
                if self.rooms.get(room["code"]) is not room or not self.bot_turn(room):
                    return
                fire(room, 1, *bot_choice(room, 1))
                if room["result"] is not None:
                    self.settle(room)
                self.save(room)
                await self.tell(room)
        finally:
            self.playing.discard(room["code"])


def setup(app, db, auth, page):
    club = Fleet(db, auth)

    async def game(request):
        return web.FileResponse(page)

    app.add_routes([web.get("/dengiz", game), web.get("/api/dengiz/ws", club.socket), web.get("/api/dengiz/leaderboard", club.ranking)])
    return club
