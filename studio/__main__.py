"""Start: python -m studio"""
import asyncio
import secrets
import time
import traceback

from . import window
from .storage import LOCAL

STILL_CLOSING = 10      # s: a copy without a window is usually just closing


async def run():
    from .program import Program
    from .server import open_socket, serve
    listener, key, program = open_socket(), secrets.token_urlsafe(32), Program()
    program.ask_to_release = window.ask_to_release

    def ready():
        window.open_window(f"http://127.0.0.1:{listener.getsockname()[1]}/#{key}")
        program.open()
    await serve(program, listener, key, ready)
    return program.left_on and program.answered is not False      # who said "no" knows it


def main():
    until = time.monotonic() + STILL_CLOSING
    while not (lock := window.only_copy()):
        if window.bring_to_front():
            return
        if time.monotonic() > until:
            return window.tell("The program is already running, but its window is not there. End “Python” in Task Manager and start again.\n\n"
                               "Программа уже запущена, но её окна нет. Заверши Python в диспетчере задач и запусти снова.")
        time.sleep(0.5)
    left_on = False
    try:
        left_on = asyncio.run(run())
    except Exception:
        LOCAL.mkdir(parents=True, exist_ok=True)
        (LOCAL / "crash.log").write_text(traceback.format_exc(), encoding="utf-8")
        window.tell(f"The program stopped because of a mistake in it. Your data are safe. Start it again. The mistake is written in {LOCAL / 'crash.log'}\n\n"
                    f"Программа остановилась из-за ошибки в ней самой. Данные целы. Запусти её снова. Ошибка записана в {LOCAL / 'crash.log'}")
    window.let_go(lock)          # the program may be started again while the message is on the screen
    if left_on:
        window.tell("The motors still hold the arm, so that it does not fall. With time they get warm. When you are done, open Perhovin Studio, bring the arm to the pose of rest and release the motors.\n\n"
                    "Моторы всё ещё держат руку, чтобы она не упала. Со временем они греются. Когда закончишь, открой Perhovin Studio, приведи руку в позу покоя и освободи моторы.")


if __name__ == "__main__":
    main()
