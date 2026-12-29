"""Runs the whole program without its window, in folders of its own. Prints the address for a test browser.

Usage: python tests/serve.py WORK [EMPTY]     Without EMPTY it opens a small project that is ready, with it no project at all.
With PRETEND_ARM=WORK the process of the arm finds two arms and two cameras from pretend.py. With SMALL_MODEL=1 a tiny model is trained.
With TINY_MODEL=1 Model 1 is a tiny one that can really lead the arm.
"""
import asyncio
import os
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
from key import Key
from studio import stop_key

if not os.environ.get("PRESS_KEYS"):          # only test_stop_key.py works with the real one
    stop_key.StopKey = Key

if __name__ != "__main__" and os.environ.get("PRETEND_ARM"):      # in every process that the program starts
    import pretend
    pretend.install(Path(os.environ["PRETEND_ARM"]))


async def run(work):
    from studio.program import Program
    from studio.server import open_socket, serve
    from studio.storage import choose_folder, choose_projects_folder, chosen_folder, projects_folder
    if not (work / "local/projects.txt").exists():
        choose_projects_folder(work)
        choose_folder(work / "data" if len(sys.argv) < 3 else None)
    chosen = (chosen_folder() or projects_folder()).resolve()
    if not projects_folder().resolve().is_relative_to(work) or not chosen.is_relative_to(work) and Path(chosen.anchor).exists():       # a disk that is not there is one of the tests
        sys.exit("a test must never open the real data folder")
    listener, program = open_socket(), Program()
    port = listener.getsockname()[1]
    if os.environ.get("RELEASE"):               # what a person answers when the window is closed
        def ask(raised, language):
            print(f"asked: raised {raised}, {language}, held {program._holds_up()}", flush=True)
            time.sleep(8)                       # longer than a program without a window lives
            print(f"still held {program._holds_up()}", flush=True)
            return os.environ["RELEASE"] == "yes"
        program.ask_to_release = ask

    def ready():
        program.open()
        print(f"http://127.0.0.1:{port}/#test-key", flush=True)
    await serve(program, listener, "test-key", ready)
    print(f"the motors have power: {program.left_on}", flush=True)


if __name__ == "__main__":
    folder = Path(sys.argv[1]).resolve()
    os.environ["STUDIO_LOCAL"] = str(folder / "local")
    os.environ["STUDIO_NO_DEVICES"] = "1"
    os.environ["STUDIO_SOUNDS"] = str(folder / "sounds")        # a test never opens a microphone
    (folder / "sounds").mkdir(exist_ok=True)
    if len(sys.argv) < 3 and not (folder / "data").exists() and not (folder / "local/folder.txt").exists():
        from bench import make_project
        make_project(folder / "data", model=bool(os.environ.get("TINY_MODEL")))
    (folder / "home").mkdir(exist_ok=True)
    os.environ["USERPROFILE"] = str(folder / "home")
    os.environ.setdefault("STUDIO_FIRST", str(folder / "first"))      # the real one is never opened
    if os.environ.get("SMALL_MODEL"):
        from bench import small_model
        small_model()
    asyncio.run(run(folder))
