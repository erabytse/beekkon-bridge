"""
BeekKon Bridge - TCP transport

Frame: [4 bytes: length, big-endian] [encrypted MessagePack data]

A connection stays open for as long as both sides are alive. Waiting is normal: an answer
may take milliseconds or, when a human has to approve something, hours.
"""

from __future__ import annotations

import asyncio
import logging
import struct
from typing import Any, Callable, Dict, Optional

import msgpack

from .auth import AuthError, BeekKonAuth, Handshake, SecureSession
from .models import BeekKonMessage, MessageType

log = logging.getLogger("beekkon")

MAX_MESSAGE_SIZE = 10 * 1024 * 1024
MAX_HANDSHAKE_SIZE = 8 * 1024   # before authentication, accept only tiny messages
HANDSHAKE_TIMEOUT = 10.0
PING_INTERVAL = 15.0
SILENCE_LIMIT = 50.0            # no sign of life at all: the peer is gone


class BeekKonProtocol:
    """One authenticated, encrypted connection to one peer."""

    def __init__(self, auth: BeekKonAuth):
        self.auth = auth
        self.reader: Optional[asyncio.StreamReader] = None
        self.writer: Optional[asyncio.StreamWriter] = None
        self.session: Optional[SecureSession] = None
        self.peer_agent_id: Optional[str] = None
        self.connected = False
        self._handlers: Dict[str, Callable] = {}
        self._pending: Dict[str, asyncio.Future] = {}
        self._tasks: set = set()
        self._pinger: Optional[asyncio.Task] = None

    # ---------- connection ----------
    async def connect(self, host: str, port: int, peer: str, timeout: float = HANDSHAKE_TIMEOUT) -> None:
        """
        Connect to `peer` and prove both identities.

        Raises AuthError if the peer is not who it should be, ConnectionError otherwise.
        """
        if peer not in self.auth.trusted:
            raise AuthError(f"Agent '{peer}' is not trusted. Call trust_agent('{peer}', public_key) first.")
        try:
            await asyncio.wait_for(self._client_handshake(host, port, peer), timeout)
        except AuthError:
            await self.close()
            raise
        except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError):
            await self.close()
            raise AuthError(f"'{peer}' refused the connection. Does it trust '{self.auth.agent_id}'?") from None
        except (OSError, asyncio.TimeoutError, ValueError, KeyError, TypeError) as e:
            await self.close()
            raise ConnectionError(f"Cannot connect to '{peer}' at {host}:{port} ({type(e).__name__})") from e
        self._opened()

    async def _client_handshake(self, host, port, peer):
        self.reader, self.writer = await asyncio.open_connection(host, port)
        shake = Handshake(self.auth)
        await self._write(shake.hello())
        self.session, proof = shake.answer(await self._read(MAX_HANDSHAKE_SIZE), peer)
        await self._write(proof)
        await self._read_message(MAX_HANDSHAKE_SIZE)   # the server's encrypted "welcome"
        self.peer_agent_id = peer

    async def accept(self, reader, writer, timeout: float = HANDSHAKE_TIMEOUT) -> None:
        """Server side of the handshake."""
        self.reader, self.writer = reader, writer
        await asyncio.wait_for(self._server_handshake(), timeout)
        self._opened()

    async def _server_handshake(self):
        shake = Handshake(self.auth)
        await self._write(shake.prove(await self._read(MAX_HANDSHAKE_SIZE)))
        self.session, self.peer_agent_id = shake.finish(await self._read(MAX_HANDSHAKE_SIZE))
        await self._write_message({"type": "welcome"})

    def _opened(self):
        self.connected = True
        self._pinger = asyncio.ensure_future(self._ping())

    async def _ping(self):
        while self.connected:
            await asyncio.sleep(PING_INTERVAL)
            try:
                await self._write_message({"type": "ping"})
            except (OSError, RuntimeError):
                return

    async def close(self) -> None:
        self.connected = False
        if self._pinger:
            self._pinger.cancel()
        for future in self._pending.values():
            if not future.done():
                future.set_exception(ConnectionError(f"Connection to '{self.peer_agent_id}' was lost before it answered"))
        self._pending.clear()
        writer, self.writer = self.writer, None
        if writer:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    # ---------- frames ----------
    async def _read(self, limit: int) -> bytes:
        size = struct.unpack(">I", await self.reader.readexactly(4))[0]
        if size > limit:
            raise ValueError(f"Message too large: {size} > {limit}")
        return await self.reader.readexactly(size)

    async def _write(self, data: bytes) -> None:
        if self.writer is None:
            raise ConnectionError("Not connected")
        self.writer.write(struct.pack(">I", len(data)) + data)
        await self.writer.drain()

    async def _read_message(self, limit: int = MAX_MESSAGE_SIZE + 64) -> dict:
        message = msgpack.unpackb(self.session.decrypt(await self._read(limit)), raw=False)
        if not isinstance(message, dict):
            raise ValueError("Invalid message")
        return message

    async def _write_message(self, message: dict) -> None:
        data = msgpack.packb(message, use_bin_type=True)
        if len(data) > MAX_MESSAGE_SIZE:
            raise ValueError(f"Message too large: {len(data)} > {MAX_MESSAGE_SIZE}")
        if self.writer is None:
            raise ConnectionError("Not connected")
        await self._write(self.session.encrypt(data))   # no await in between: the order is kept

    # ---------- messages ----------
    async def send(self, message: BeekKonMessage) -> None:
        if not self.connected:
            raise ConnectionError("Not connected")
        await self._write_message(message.to_dict())

    async def receive(self) -> Optional[BeekKonMessage]:
        """Next message, or None once the connection is closed. Being idle is not an error."""
        while self.connected:
            # A timer, not asyncio.wait_for: before Python 3.12 wait_for can lose a cancellation.
            timer = asyncio.get_running_loop().call_later(SILENCE_LIMIT, self.writer.transport.abort)
            try:
                raw = await self._read_message()
                if raw.get("type") == "ping":
                    continue
                message = BeekKonMessage.from_dict(raw)
                if message.source != self.peer_agent_id:
                    raise AuthError(f"'{self.peer_agent_id}' tried to speak as '{message.source}'")
                return message
            except (EOFError, OSError):
                break
            except (AuthError, ValueError, TypeError) as e:
                log.warning("Connection with '%s' closed: %s", self.peer_agent_id, e)
                break
            finally:
                timer.cancel()
        self.connected = False
        return None

    async def send_request(self, target: str, task: str, data: Dict[str, Any],
                           timeout: Optional[float] = 30.0) -> BeekKonMessage:
        """Send a request and wait for its answer. `timeout=None` waits as long as it takes."""
        message = BeekKonMessage(type=MessageType.REQUEST.value, source=self.auth.agent_id, target=target,
                                 payload={"task": task, "data": data})
        future = asyncio.get_running_loop().create_future()
        self._pending[message.id] = future
        try:
            await self.send(message)
            return await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError:
            raise TimeoutError(f"'{target}' did not answer '{task}' within {timeout:g} s") from None
        finally:
            self._pending.pop(message.id, None)

    async def send_response(self, request_id: str, success: bool, data: Optional[Dict[str, Any]] = None,
                            error: Optional[str] = None) -> None:
        await self.send(BeekKonMessage(
            type=MessageType.RESPONSE_MSG.value, source=self.auth.agent_id, target=self.peer_agent_id or "*",
            payload={"request_id": request_id, "success": success, "data": data or {}, "error": error}))

    def register_handler(self, message_type: str, handler: Callable) -> None:
        self._handlers[getattr(message_type, "value", str(message_type))] = handler

    async def dispatch(self, message: BeekKonMessage) -> None:
        if message.type == MessageType.RESPONSE_MSG.value:
            future = self._pending.get(message.payload.get("request_id"))
            if future and not future.done():
                future.set_result(message)
            return
        handler = self._handlers.get(message.type)
        if handler:
            result = handler(message)
            if asyncio.iscoroutine(result):
                await result

    async def listen(self) -> None:
        """Read until the connection closes. A slow handler never blocks the next message."""
        try:
            while True:
                message = await self.receive()
                if message is None:
                    break
                task = asyncio.ensure_future(self._dispatch_safely(message))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        finally:
            await self.close()

    async def _dispatch_safely(self, message):
        try:
            await self.dispatch(message)
        except ConnectionError:
            log.warning("'%s' left before its answer was ready", self.peer_agent_id)
        except Exception:
            log.exception("Handler for '%s' failed", message.type)


class BeekKonServer:
    """Accepts connections from trusted agents."""

    def __init__(self, auth: BeekKonAuth, host: str = "0.0.0.0", port: int = 8765):
        self.auth, self.host, self.port = auth, host, port
        self.server: Optional[asyncio.AbstractServer] = None
        self.connections: set = set()
        self._on_connection: Optional[Callable] = None

    def on_connection(self, callback: Callable) -> None:
        """`callback(protocol)` registers handlers. Listening starts right after it."""
        self._on_connection = callback

    async def _handle_client(self, reader, writer) -> None:
        protocol = BeekKonProtocol(self.auth)
        try:
            await protocol.accept(reader, writer)
        except (AuthError, EOFError, OSError, asyncio.TimeoutError, ValueError, KeyError, TypeError) as e:
            log.warning("Connection refused: %s", e or type(e).__name__)
            await protocol.close()
            return
        self.connections.add(protocol)
        try:
            if self._on_connection:
                result = self._on_connection(protocol)
                if asyncio.iscoroutine(result):
                    await result
            await protocol.listen()
        finally:
            self.connections.discard(protocol)

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle_client, self.host, self.port)
        self.port = self.server.sockets[0].getsockname()[1]   # useful with port=0

    async def stop(self) -> None:
        if self.server:
            self.server.close()
        for protocol in list(self.connections):
            await protocol.close()

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, *_):
        await self.stop()
