import json

import httpx
import pytest

from chawkidaar.config import TelegramConfig
from chawkidaar.loops.events import EventBus, LoopFailed, WaitingForApproval
from chawkidaar.telegram import TelegramBot, TelegramError, TelegramNotifier

TOKEN = "123:very-secret"


def make(handler):
    calls = []

    def answer(request):
        method = request.url.path.rsplit("/", 1)[-1]
        data = json.loads(request.content)
        calls.append((method, data))
        return handler(method, data)

    config = TelegramConfig(enabled=True, bot_token=TOKEN, chat_id="55")
    client = httpx.Client(transport=httpx.MockTransport(answer))
    return TelegramBot(config, client), calls


def ok(result=True):
    return httpx.Response(200, json={"ok": True, "result": result})


def press(number, data, chat=55):
    return {
        "update_id": number,
        "callback_query": {
            "id": str(number),
            "data": data,
            "message": {"chat": {"id": chat}},
        },
    }


def test_buttons_carry_the_run():
    bot, calls = make(lambda *_: ok())
    describe = {"run_id": "r1", "task": "Fix it", "changes": ["M a.py"]}
    bus = EventBus()
    TelegramNotifier(bot, lambda: describe).attach(bus)
    bus.publish(WaitingForApproval(project_name="shop"))
    assert len(calls) == 1
    data = calls[0][1]
    assert data["chat_id"] == "55" and "Fix it" in data["text"]
    keys = data["reply_markup"]["inline_keyboard"][0]
    assert [k["callback_data"] for k in keys] == ["yes:r1", "no:r1"]


@pytest.mark.parametrize(
    "updates, expected",
    [
        ([press(1, "yes:r1")], True),
        ([press(1, "no:r1")], False),
        ([press(1, "yes:r1", chat=99)], None),
        ([press(1, "yes:old")], None),
        ([press(1, "rubbish")], None),
        ([press(1, "yes:old"), press(2, "no:r1"), press(3, "yes:r1")], False),
        ([], None),
    ],
)
def test_only_the_right_press_counts(updates, expected):
    bot, _ = make(lambda method, _: ok(updates if method == "getUpdates" else True))
    assert bot.decision("r1") is expected


def test_token_never_shows_in_errors():
    def broken(*_):
        raise httpx.ConnectError(f"cannot reach /bot{TOKEN}/sendMessage")

    bot, _ = make(broken)
    with pytest.raises(TelegramError) as err:
        bot.send("hi")
    assert TOKEN not in str(err.value) and err.value.__cause__ is None
    assert bot.decision("r1") is None


def test_token_never_shows_in_the_log(caplog):
    caplog.set_level("INFO")
    bot, _ = make(lambda *_: ok())
    bot.send("hi")
    assert TOKEN not in caplog.text


def test_telegram_trouble_does_not_stop_the_loop():
    refused = httpx.Response(200, json={"ok": False, "description": "chat not found"})
    bot, _ = make(lambda *_: refused)
    bus = EventBus()
    TelegramNotifier(bot, dict).attach(bus)
    bus.publish(LoopFailed(payload={"reason": "x"}))
    with pytest.raises(TelegramError, match="chat not found"):
        bot.send("hi")
