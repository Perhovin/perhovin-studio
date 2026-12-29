"""Another process of the program, with a pipe in each direction. A process that hangs never blocks this one."""
import asyncio
import importlib
import multiprocessing
import os
import queue
import threading


def _run(module, *arguments):
    """Heavy libraries are loaded only here, in the other process."""
    os.environ["OPENBLAS_NUM_THREADS"] = os.environ["MKL_NUM_THREADS"] = "1"     # otherwise numpy reserves memory for every core
    importlib.import_module(f".{module}", __package__).main(*arguments)


class Child:
    def __init__(self, module, options, on_report, on_end):
        """Runs main() of a module. on_report(content) and on_end() are called in the event loop of the caller."""
        context, self._loop = multiprocessing.get_context("spawn"), asyncio.get_running_loop()
        commands, self._commands = context.Pipe(duplex=False)
        self._reports, reports = context.Pipe(duplex=False)
        self._on_report, self._on_end = on_report, on_end
        self._waiting = queue.SimpleQueue()
        self._process = context.Process(target=_run, args=(module, commands, reports, options), daemon=True)
        self._process.start()
        commands.close()
        reports.close()
        for work in (self._read, self._write):
            threading.Thread(target=work, daemon=True, name=f"child {work.__name__}").start()

    def send(self, command):
        self._waiting.put(command)

    def _write(self):
        try:
            while (command := self._waiting.get()) is not None:
                self._commands.send(command)
        except OSError:
            pass                      # the other process is gone, _read reports it
        self._commands.close()

    def _read(self):
        try:
            while True:
                self._tell(lambda content=self._reports.recv(): self._on_report(content))
        except (EOFError, OSError):
            self._tell(lambda: self._on_end())

    def _tell(self, function):
        try:
            self._loop.call_soon_threadsafe(function)
        except RuntimeError:
            pass                      # this program is closing too

    def forget(self):
        """Nothing more is wanted from this process."""
        self._on_report, self._on_end = (lambda content: None), (lambda: None)

    def kill(self):
        self.forget()
        self._waiting.put(None)
        self._process.kill()

    async def finish(self, seconds):
        """Closes the pipe, which the other process takes as a goodbye, and kills it only if it does not leave."""
        self.forget()
        self._waiting.put(None)
        await asyncio.to_thread(self._process.join, seconds)
        if self._process.is_alive():
            self._process.kill()
