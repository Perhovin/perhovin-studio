"""The page of the window and its connection. Only this computer can reach it, and only the window knows the key."""
import asyncio
import contextlib
import json
import logging
import mimetypes
import re
import secrets
import socket
from collections import deque
from pathlib import Path
from urllib.parse import parse_qs

import uvicorn
from starlette.applications import Starlette
from starlette.responses import FileResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

HERE = Path(__file__).parent
PICTURES = {"front": 0, "gripper": 1, "reference": 2, "view": 3, "recorded": 4}      # first byte of a binary message
PATIENCE = 500                                             # unsent messages, then the window is taken as dead
PIECE = 2 * 1024 * 1024                                    # bytes of a video in one answer, the player asks for the next ones


class Window:
    """One open page. Old states and pictures are skipped when the page is slow."""

    def __init__(self, connection, program):
        self._connection, self._program = connection, program
        self._messages, self._newest, self._wake = deque(), {}, asyncio.Event()

    def send(self, message):
        if len(self._messages) < PATIENCE:
            self._messages.append(message)
        self._wake.set()

    def push(self, kind, content):
        if kind == "picture":
            kind, picture = content
            content = bytes([PICTURES[kind]]) + picture
        elif kind not in ("live", "program", "data", "training", "trainer", "drive"):
            return self.send({"type": kind, "content": content})
        self._newest.pop(kind, None)        # the newest goes to the end: pictures and states keep their order
        self._newest[kind] = content
        self._wake.set()

    async def deliver(self):
        """After a mistake the connection is closed, and the page asks for everything anew. Otherwise it would go on showing old numbers while the arm moves."""
        try:
            await self._deliver()
        except WebSocketDisconnect:
            pass                                 # the page is gone
        except Exception:
            logging.exception("the window gets nothing more")
            with contextlib.suppress(RuntimeError):
                await self._connection.close()

    async def _deliver(self):
        while True:
            await self._wake.wait()
            self._wake.clear()
            while self._messages:
                await self._connection.send_text(json.dumps(self._messages.popleft(), ensure_ascii=False))
            newest, self._newest = self._newest, {}
            for kind, content in newest.items():
                if isinstance(content, bytes):
                    await self._connection.send_bytes(content)
                else:
                    content = self._program.state() if kind == "program" else content
                    await self._connection.send_text(json.dumps({"type": kind, "content": content}, ensure_ascii=False))


class Guard:
    """Refuses other sites and other programs before anything else looks at the request."""

    def __init__(self, app, port, key):
        self._app, self._key = app, key
        self._host = f"127.0.0.1:{port}"
        policy = (f"default-src 'self'; connect-src 'self' ws://{self._host}; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
                  "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self._headers = [(b"content-security-policy", policy.encode()), (b"x-content-type-options", b"nosniff"), (b"cache-control", b"no-store"),
                         (b"cross-origin-resource-policy", b"same-origin"), (b"referrer-policy", b"no-referrer")]

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self._app(scope, receive, send)
        headers = {name: value.decode("latin-1") for name, value in scope["headers"]}
        allowed = headers.get(b"host") == self._host
        if scope["type"] == "websocket":
            key = parse_qs(scope["query_string"].decode("latin-1")).get("key", [""])[0]
            if not (allowed and headers.get(b"origin") == f"http://{self._host}" and secrets.compare_digest(key.encode(), self._key.encode())):
                logging.warning("a connection was refused")
                return await send({"type": "websocket.close", "code": 1008})
            return await self._app(scope, receive, send)
        if not allowed:
            return await PlainTextResponse("Not here", 403)(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), *self._headers]
            await send(message)
        await self._app(scope, receive, send_with_headers)


def piece(file, wanted):
    """The answer to "bytes=5-" of the player, at most PIECE long. The file is closed at once: Windows moves no folder in which a file is open."""
    size, first, last = file.stat().st_size, int(wanted[1]), int(wanted[2] or -1)
    if first >= size:
        return Response(status_code=416, headers={"content-range": f"bytes */{size}"})
    last = min(size - 1, first + PIECE - 1, last if last >= first else size)
    with open(file, "rb") as opened:
        opened.seek(first)
        content = opened.read(last - first + 1)
    return Response(content, 206, {"content-range": f"bytes {first}-{first + len(content) - 1}/{size}", "accept-ranges": "bytes"}, mimetypes.guess_type(file.name)[0])


def make_app(program, port, key):
    async def live(connection):
        await connection.accept()
        window = Window(connection, program)
        program.window_opened(window)
        delivery = asyncio.create_task(window.deliver())
        try:
            while True:
                try:
                    message = json.loads(await connection.receive_text())
                    program.receive(window, message)
                except WebSocketDisconnect:
                    break
                except (ValueError, KeyError, TypeError, AttributeError) as error:
                    logging.warning("a message of the window was not understood: %r", error)
        finally:
            delivery.cancel()
            program.window_closed(window)

    async def messages(request):
        return FileResponse(HERE / "messages.json")

    async def media(request):
        """Videos and pictures of the data folder. The player asks for them piece by piece."""
        file = program.data and program.data.file(request.path_params["path"]) if secrets.compare_digest(request.query_params.get("key", "").encode(), key.encode()) else None
        if not file or not file.is_file():
            return PlainTextResponse("Not here", 404)
        wanted = re.fullmatch(r"bytes=(\d+)-(\d*)", request.headers.get("range", ""))
        try:
            return await asyncio.to_thread(piece, file, wanted) if wanted else FileResponse(file)
        except FileNotFoundError:                    # thrown away in this moment
            return PlainTextResponse("Not here", 404)

    pages = Starlette(routes=[WebSocketRoute("/live", live), Route("/messages.json", messages), Route("/media/{path:path}", media), Mount("/", StaticFiles(directory=HERE / "web", html=True))])
    return Guard(pages, port, key)


def open_socket():
    """A free port that no other program can share."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    listener.bind(("127.0.0.1", 0))
    return listener


async def serve(program, listener, key, on_ready):
    """Runs until the program is finished."""
    app = make_app(program, listener.getsockname()[1], key)
    # At level "info" uvicorn would write the address with the key into the log.
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, log_level="warning", access_log=False, lifespan="off", ws_max_size=65536, ws_ping_interval=None, timeout_graceful_shutdown=1))
    serving = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started and not serving.done():
        await asyncio.sleep(0.01)
    on_ready()
    await program.run()
    server.should_exit = True
    await serving
