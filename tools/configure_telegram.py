from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trend_reaper.notifications import send_telegram


ENV_PATH = Path(".env.local")


def prompt_token() -> str:
    try:
        import tkinter as tk
        from tkinter import simpledialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        value = simpledialog.askstring(
            "Trend Reaper Telegram Setup",
            "Paste only the bot token from BotFather:",
            show="*",
            parent=root,
        )
        root.destroy()
        return (value or "").strip()
    except Exception:
        # Visible fallback is preferable to an input that silently rejects paste.
        return input("Paste the Telegram bot token, then press Enter: ").strip()


def update_env(values: dict[str, str]) -> None:
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    found: set[str] = set()
    output: list[str] = []
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            key = line.split("=", 1)[0].strip()
            if key in values:
                output.append(f"{key}={values[key]}")
                found.add(key)
                continue
        output.append(line)
    for key, value in values.items():
        if key not in found:
            output.append(f"{key}={value}")
    ENV_PATH.write_text("\n".join(output).rstrip() + "\n", encoding="utf-8")


def main() -> None:
    token = prompt_token()
    if not token:
        raise SystemExit("No token entered.")
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{30,}", token):
        raise SystemExit(f"The pasted value does not look like a complete Telegram bot token (received {len(token)} characters). Copy only the token from BotFather and try again.")
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getMe", timeout=20) as response:
            identity = json.load(response)
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"Telegram rejected the token (HTTP {exc.code}). Copy a fresh token from BotFather and try again.") from None
    if not identity.get("ok"):
        raise SystemExit("Telegram rejected the token. Copy a fresh token from BotFather and try again.")
    print(f"Token accepted for bot @{identity['result'].get('username', 'unknown')}.")
    input("Open your new bot in Telegram, send it /start, then press Enter here...")
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates?timeout=10&allowed_updates=%5B%22message%22%5D", timeout=20) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"Telegram could not retrieve the bot conversation (HTTP {exc.code}).") from None
    private_chats = [item.get("message", {}).get("chat", {}) for item in payload.get("result", [])]
    private_chats = [chat for chat in private_chats if chat.get("id") and chat.get("type") == "private"]
    if not private_chats:
        raise SystemExit("No private chat found. Send /start to the bot and run this setup again.")
    chat_id = str(private_chats[-1]["id"])
    update_env({"TELEGRAM_BOT_TOKEN": token, "TELEGRAM_CHAT_ID": chat_id})
    send_telegram("Trend Reaper Telegram alerts are connected. New paper setups and closed simulations will appear here.", token=token, chat_id=chat_id)
    print("Telegram connected successfully. The token and chat ID were saved only in .env.local.")


if __name__ == "__main__":
    main()
