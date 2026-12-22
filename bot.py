"""Telegram bot that opens the Stack game as a Mini App.

Environment variables:
  BOT_TOKEN  token from @BotFather
  GAME_URL   public HTTPS address of index.html (GitHub Pages, Netlify, ...)
"""
import logging
import os

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Update,
    WebAppInfo,
)
from telegram.ext import Application, CommandHandler, ContextTypes

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)

BOT_TOKEN = os.environ["BOT_TOKEN"]
GAME_URL = os.environ["GAME_URL"]
# Raise this number when Telegram keeps showing an old version of the games.
GAME_VERSION = "3"

if not GAME_URL.startswith("https://"):
    raise SystemExit("GAME_URL must start with https:// (Telegram requires HTTPS)")

GAME_URL += ("&" if "?" in GAME_URL else "?") + "v=" + GAME_VERSION


def play_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🎮 O'ynash", web_app=WebAppInfo(url=GAME_URL))]]
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    name = update.effective_user.first_name if update.effective_user else "friend"
    await update.message.reply_text(
        f"Hello, {name}!\n\n"
        "Stack: Place the blocks precisely on top of each other and build the tallest tower.\n"
        "Tap the button below to start.",
        reply_markup=play_keyboard(),
    )


async def play(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("Tayyormisiz?", reply_markup=play_keyboard())


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Ekranga bosib, harakatlanayotgan blokni tushiring.\n"
        "Aniq tushirsangiz blok o'z o'lchamini saqlaydi, aks holda ortiqcha qismi kesiladi.\n"
        "Skins tugmasi orqali 20 xil rangni tanlashingiz mumkin.\n\n"
        "/play - o'yinni ochish"
    )


async def post_init(app: Application) -> None:
    # Puts a "Play" button next to the message field in the chat.
    await app.bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="O'ynash", web_app=WebAppInfo(url=GAME_URL))
    )


def main() -> None:
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("play", play))
    app.add_handler(CommandHandler("help", help_cmd))
    app.run_polling()


if __name__ == "__main__":
    main()
