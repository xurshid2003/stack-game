# Stack — Telegram bot

Bot o'yinni Telegram ichida (Mini App) ochadi. Uchta fayl kerak:

- `index.html` — o'yinning o'zi
- `bot.py` — bot
- `requirements.txt` — kerakli kutubxona

## 1. Bot yaratish

1. Telegram'da **@BotFather** ga yozing.
2. `/newbot` yuboring, nom va `...bot` bilan tugaydigan username bering.
3. U sizga **token** beradi. Uni hech kimga bermang.

## 2. O'yinni internetga qo'yish

Telegram Mini App faqat **HTTPS** manzilni ochadi, shuning uchun `index.html` ni biror joyga joylash kerak. Eng oson bepul yo'llar:

- **Netlify Drop**: app.netlify.com/drop sahifasiga `index.html` ni tashlang, manzil beradi.
- **GitHub Pages**: yangi repo oching, `index.html` ni yuklang, Settings, Pages bo'limida yoqing.
- **Cloudflare Pages** ham mos keladi.

Oxirida `https://sizning-manzil.netlify.app/` kabi manzil chiqadi.

## 3. Botni ishga tushirish

```bash
pip install -r requirements.txt

# Linux / macOS
export BOT_TOKEN="BotFather bergan token"
export GAME_URL="https://sizning-manzil.netlify.app/"
python bot.py

# Windows (PowerShell)
$env:BOT_TOKEN="BotFather bergan token"
$env:GAME_URL="https://sizning-manzil.netlify.app/"
python bot.py
```

Botga `/start` yozing, "O'ynash" tugmasini bosing, o'yin Telegram ichida ochiladi.

## 4. Doim ishlab turishi uchun

`python bot.py` yopilsa bot ham to'xtaydi. Doim ishlashi uchun uni serverga qo'ying: Railway, Render, Fly.io yoki oddiy VPS. Muhit o'zgaruvchilari (`BOT_TOKEN`, `GAME_URL`) o'sha xizmat sozlamalarida kiritiladi.

## Eslatma

- O'yinning eng yaxshi natijasi va tanlangan skin har bir foydalanuvchining telefonida saqlanadi. Umumiy reyting (leaderboard) hozircha yo'q, uni qo'shish uchun bot yoki server tomonida ma'lumotlar bazasi kerak bo'ladi.

## Global reyting

Reyting uchun `server.py` o‘yinni va reyting API manzillarini bir xil domenda ishlatadi.

1. `pip install -r requirements.txt`
2. `BOT_TOKEN` muhit o‘zgaruvchisini belgilang.
3. `python server.py` ni ishga tushiring. Hostingda HTTPS manzilini sozlang.
4. `GAME_URL` ni shu serverning HTTPS manziliga belgilang va `python bot.py` ni ishga tushiring.

Server `leaderboard.sqlite3` faylida rekordlarni saqlaydi. Hostingda bu fayl uchun doimiy disk kerak. `STACK_DB` orqali fayl joyini o‘zgartirish mumkin. Bitta server nusxasini ishlating.

Reyting Telegram orqali ochilgan o‘yindan natija oladi. Ball o‘yin qurilmasidan yuboriladi, shu sababli soxta ball yuborish imkoniyati mavjud. Musobaqa uchun o‘yin natijasini serverda tekshirish kerak.

## Game launcher
The Railway root URL opens the Fox Game selection screen.
- /stack — Stack
- /2048 — 2048, with a separate leaderboard

Deploy index.html, stack.html, tile2048.html and server.py together.
Keep BOT_TOKEN and STACK_DB configured on the game server and keep the persistent volume attached. The bot GAME_URL remains the Railway root URL.

## Catch Up
Catch Up is available at /catchup and from the game launcher. It has its own leaderboard and uses the existing persistent database.

## Shashka

Russian draughts at `/shashka`: with a friend by invitation link, against the computer, or two players on one phone. Rules, rooms and ratings are in `checkers.py`; games are stored in the same database. The invitation link is `t.me/<bot>?start=sh_CODE`, so `bot.py` must run the same version. Set `BOT_USERNAME` on the game server if the bot is renamed.

Beating the computer pays game money (10, 15 or 20). `checkers.py` replays the game before paying. Boards and pieces cost 100, 250 or 500; prices are in `PRICES` in `checkers.py` and `PRICE` in `shashka.html`, and must match.

During a game with a friend there is a chat (text, emoji, stickers drawn in `shashka.html`) and voice. Speech goes through the game server as small 16 kHz pieces (about 1 MB a minute per speaker) and is never stored; the last 40 chat messages are kept with the room for 7 days.

## Dengiz jangi

Battleship at `/dengiz` (`dengiz.html`, `battleship.py`): with a friend by link (`?start=dj_CODE`), with a random online opponent, or against the computer. `battleship.Fleet` extends `checkers.Club`, so rooms, chat, voice and ratings are shared code. The server never sends hidden ships. Beating the computer pays into the same game money as Shashka. The chat, sticker and voice code in `dengiz.html` is a copy of the one in `shashka.html`: change both.

## So‘z top

Uzbek word game at `/soztop` (`soztop.html`, `soztop.py`): one word a day for everyone, and practice without limit. The word stays on the server until the game is over. The first try gives 6 points, the last one 1; finding the daily word pays 10 of the same game money as Shashka. Add new words to the end of `WORDS` in `soztop.py`: exactly five letters, where O‘, G‘, Sh and Ch count as one. Changing the list also changes the order of the coming daily words.

## Skanvord

Arrow crosswords at `/skanvord` in Uzbek, Russian and English, 15 levels each (`skanvord.html`, `skanvord.py`, `skanvord_uz.json`, `skanvord_ru.json`, `skanvord_en.json`). The server checks every word and pays into the same game money as Shashka: 2-4 for a word, 5 for five in a row, 15 for a level, 10 more with no mistakes or hints. Themes and letter skins cost 50 to 500; `PRICES` in `skanvord.py` and `skanvord.html` must match.

To add levels, add words to `skanvord_make.py`, raise `LEVELS` and run `python skanvord_make.py uz ru en`. Published levels stay as they are.

## Juftini top

Memory game at `/juftlik` (`juftlik.html`, `juftlik.py`): 30 levels from 4x4 to 6x8 against the clock, with look-alike pictures, bombs, cards that change places and levels with sets of three. There is also an endless pyramid (`PYRAMID_AFTER` says after how many levels it opens, now 0): 6x6 on top, 20 floors down to 200x200, and the last floor repeats. Levels are in `LEVELS`, floors in `PYRAMID` in `juftlik.py` and `FLOORS` in `juftlik.html`.

The phone gets the cards when a game starts, so a card opens without waiting for the network; a player who reads the page code can therefore see them. The server plays the game again from the list of opened cards before it pays. The rules and the random numbers are written twice, in `juftlik.py` and `juftlik.html`: change both.

Money is the same as in Shashka: 1-3 for a pair (first win of a level only), 10 for every new star, in the pyramid 1 for 5 pairs and the width of a floor for opening it. `PRICES` in both files must match. The pictures are drawn as 12x12 text in `SETS` in `juftlik.html`; each set needs 12 shapes.
