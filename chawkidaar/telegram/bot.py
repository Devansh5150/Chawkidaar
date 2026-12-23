"""Telegram alerts, and Approve and Reject buttons.

Talks to the Bot API directly. The bot token is part of every address there, so
addresses are never logged and never appear in an error.
"""

import logging
from typing import Any, Callable, Dict, Optional

import httpx

from chawkidaar.config.schema import TelegramConfig
from chawkidaar.loops.events import EventBus, LoopEvent

logger = logging.getLogger("chawkidaar.telegram")
# httpx logs each address at INFO, which would write the token to the log.
logging.getLogger("httpx").setLevel(logging.WARNING)

LIMIT = 4_000  # Telegram allows 4,096 characters in a message.


class TelegramError(Exception):
    """Telegram could not be reached, or refused."""


class TelegramBot:
    """Sends messages to one chat and listens to that chat alone."""

    def __init__(self, config: TelegramConfig, client: Optional[httpx.Client] = None):
        self.config = config
        self._client = client or httpx.Client(timeout=20)
        self._offset = 0

    def _call(self, method: str, data: Dict[str, Any]) -> Any:
        url = f"https://api.telegram.org/bot{self.config.bot_token}/{method}"
        try:
            answer = self._client.post(url, json=data).json()
        except (httpx.HTTPError, ValueError) as err:
            # "from None": the original error carries the address.
            raise TelegramError(
                f"Could not reach Telegram ({type(err).__name__})."
            ) from None
        if not answer.get("ok"):
            raise TelegramError(f"Telegram said: {answer.get('description', 'no')}")
        return answer.get("result")

    def send(self, text: str, ask_about: str = "") -> None:
        """Send a message, with buttons if it asks about a run."""
        data: Dict[str, Any] = {"chat_id": self.config.chat_id, "text": text[:LIMIT]}
        if ask_about:
            data["reply_markup"] = {
                "inline_keyboard": [
                    [
                        {"text": "Approve", "callback_data": f"yes:{ask_about}"},
                        {"text": "Reject", "callback_data": f"no:{ask_about}"},
                    ]
                ]
            }
        self._call("sendMessage", data)

    def decision(self, run_id: str) -> Optional[bool]:
        """Look for a pressed button. Presses from other chats or runs don't count."""
        try:
            updates = self._call(
                "getUpdates",
                {
                    "offset": self._offset,
                    "timeout": 5,
                    "allowed_updates": ["callback_query"],
                },
            )
        except TelegramError as err:
            logger.warning(str(err))
            return None
        answer = None
        for update in updates:
            self._offset = update["update_id"] + 1
            press = update.get("callback_query") or {}
            chat = str(((press.get("message") or {}).get("chat") or {}).get("id", ""))
            if chat != self.config.chat_id.strip():
                continue
            choice, _, about = str(press.get("data", "")).partition(":")
            fits = about == run_id and choice in ("yes", "no") and answer is None
            if fits:
                answer = choice == "yes"
            reply = "Got it." if fits else "That run is already closed."
            try:
                self._call(
                    "answerCallbackQuery",
                    {"callback_query_id": press.get("id"), "text": reply},
                )
            except TelegramError as err:
                logger.warning(str(err))
        if answer is not None:
            self._confirm()
        return answer

    def _confirm(self) -> None:
        """Tell Telegram that the presses were read, so they don't come again."""
        try:
            self._call("getUpdates", {"offset": self._offset, "timeout": 0})
        except TelegramError as err:
            logger.warning(str(err))


class TelegramNotifier:
    """Turns loop events into messages."""

    def __init__(self, bot: TelegramBot, describe: Callable[[], Dict[str, Any]]):
        self.bot = bot
        self.describe = describe

    def attach(self, bus: EventBus) -> None:
        for name in self.bot.config.notification_events:
            bus.subscribe(name, self.on_event)
        # Without this message there would be no buttons to press.
        bus.subscribe("WaitingForApproval", self.on_event)

    def on_event(self, event: LoopEvent) -> None:
        run = self.describe()
        head = f"{event.project_name}, attempt {run.get('attempts', 1)}: "
        ask = ""
        if event.event_type == "WaitingForApproval":
            files = "\n".join(run.get("changes", [])[:20])
            text = f"ready for you.\n\n{run.get('task', '')[:600]}\n\n"
            text += f"{run.get('checks', '')}\n\n{files}"
            ask = run.get("run_id", "")
        else:
            text = {
                "LoopStarted": f"started.\n\n{run.get('task', '')[:600]}",
                "VerificationStarted": "running the checks.",
                "VerificationPassed": f"{run.get('checks', 'checks passed')}.",
                "VerificationFailed": f"{run.get('checks', 'checks failed')}.",
                "LoopApproved": "approved.",
                "LoopFailed": f"stopped. {event.payload.get('reason', '')[:800]}",
                "LoopPaused": "paused.",
            }.get(event.event_type, event.event_type)
        try:
            self.bot.send(head + text, ask)
        except TelegramError as err:
            logger.warning(str(err))
