"""
BeekKon Bridge - High-level agent API
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple

from .auth import BeekKonAuth, derive_signing_key
from .discovery import BeekKonDiscovery, PeerInfo
from .protocol import BeekKonProtocol, BeekKonServer

log = logging.getLogger("beekkon")


class BeekKonAgent:
    """
    An agent that others can find, trust and ask for work.

    Example:
        agent = BeekKonAgent("accounting", secret="a-long-private-secret-of-32-chars-min",
                             capabilities=["create_invoice"])
        agent.trust_agent("crm", "<public key of crm>")

        @agent.handler("create_invoice")
        def create_invoice(data):
            return {"total": data["amount"] * 1.2}

        agent.start()
    """

    def __init__(self, name: str, secret: str, capabilities: Optional[List[str]] = None, port: int = 8765,
                 host: str = "0.0.0.0", discovery: bool = True):
        """
        Args:
            name: public name of the agent
            secret: master secret, at least 32 characters. Never share it.
            capabilities: what the agent announces to the network
            port: TCP port (0 picks a free one)
            host: address to listen on. "127.0.0.1" accepts only this machine.
            discovery: False disables UDP discovery; use add_peer() instead
        """
        self.name, self.host, self.port = name, host, port
        self.capabilities = list(capabilities or [])
        self.auth = BeekKonAuth(name, secret)
        self.server = BeekKonServer(self.auth, host, port)
        self.discovery = BeekKonDiscovery(name, self.capabilities, port, self.auth.public_key, host=host) \
            if discovery else None
        self.handlers: Dict[str, Callable] = {}
        self._addresses: Dict[str, Tuple[str, int]] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop: Optional[asyncio.Event] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._error: Optional[BaseException] = None
        self._pool = ThreadPoolExecutor(max_workers=64, thread_name_prefix="beekkon")

    # ---------- trust ----------
    @property
    def public_key(self) -> str:
        """Give this to the agents that should trust you. It is not a secret."""
        return self.auth.public_key

    def trust_agent(self, agent_name: str, public_key: str) -> None:
        """Trust an agent by its public key: it may send you requests, and you may send it some."""
        self.auth.trust(agent_name, public_key)

    def authorize_agent(self, agent_name: str, agent_secret: str) -> None:
        """
        Trust an agent whose secret you hold.

        Handy for a demo where one person runs every agent. Otherwise use trust_agent():
        secrets are not meant to be shared.
        """
        self.trust_agent(agent_name, derive_signing_key(agent_name, agent_secret).verify_key.encode().hex())

    def add_peer(self, agent_name: str, ip: str, port: int) -> None:
        """Give the address of an agent directly, when UDP discovery is blocked or crosses networks."""
        self._addresses[agent_name] = (ip, port)

    # ---------- handlers ----------
    def handler(self, task_name: str):
        """
        Register the function that performs a task: `def f(data)` or `async def f(data)`.

        Normal functions run in their own thread, so a slow model never freezes the agent.
        """
        def decorator(func: Callable):
            self.handlers[task_name] = func
            return func
        return decorator

    def _on_connection(self, protocol: BeekKonProtocol) -> None:
        async def on_request(message):
            task, data = message.payload.get("task"), message.payload.get("data") or {}
            func = self.handlers.get(task)
            if func is None:
                await protocol.send_response(message.id, False, error=f"Unknown task: {task}")
                return
            try:
                if inspect.iscoroutinefunction(func):
                    result = await func(data)
                else:
                    result = await self._loop.run_in_executor(self._pool, func, data)
                await protocol.send_response(message.id, True, result if isinstance(result, dict) else {"result": result})
            except ConnectionError:
                raise
            except Exception as e:
                log.warning("Task '%s' failed: %r", task, e)
                await protocol.send_response(message.id, False, error=str(e) or type(e).__name__)
        protocol.register_handler("request", on_request)

    # ---------- life cycle ----------
    async def serve(self) -> None:
        """Run inside your own event loop, until stop() is called or the task is cancelled."""
        self._loop, self._stop = asyncio.get_running_loop(), asyncio.Event()
        self.server.on_connection(self._on_connection)
        try:
            await self.server.start()
            self.port = self.server.port
            if self.discovery:
                self.discovery.port = self.port
                self.discovery.start()
            log.info("Agent '%s' listening on %s:%s", self.name, self.host, self.port)
            self._ready.set()
            await self._stop.wait()
        finally:
            self._ready.clear()
            if self.discovery:
                await self._loop.run_in_executor(None, self.discovery.stop)
            await self.server.stop()
            self._loop = None

    def start(self, blocking: bool = True) -> None:
        """
        Start the agent.

        blocking=True keeps the program running until Ctrl+C.
        blocking=False returns as soon as the agent is ready, or raises if it cannot start.
        """
        if blocking:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                pass
            else:
                raise RuntimeError("An event loop is already running: use 'await agent.serve()' instead of start()")
            asyncio.run(self.serve())
            return
        self._error = None
        self._thread = threading.Thread(target=self._run_in_thread, daemon=True, name=f"beekkon-{self.name}")
        self._thread.start()
        while not self._ready.wait(0.02):
            if not self._thread.is_alive():
                raise self._error or RuntimeError("The agent stopped while starting")

    def _run_in_thread(self) -> None:
        try:
            asyncio.run(self.serve())
        except BaseException as e:
            self._error = e

    def stop(self) -> None:
        """Stop the agent. Safe to call from any thread, and more than once."""
        loop, stop = self._loop, self._stop
        if loop and stop:
            try:
                loop.call_soon_threadsafe(stop.set)
            except RuntimeError:
                pass
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=5)

    # ---------- requests ----------
    def get_peers(self, capability: Optional[str] = None) -> List[PeerInfo]:
        """Agents seen on the local network. Seeing an agent does not mean trusting it."""
        return self.discovery.get_peers(capability) if self.discovery else []

    async def _find(self, target: str, wait: float) -> Tuple[str, int]:
        deadline = time.monotonic() + wait
        while True:
            if target in self._addresses:
                return self._addresses[target]
            peer = self.discovery.get_peer(target) if self.discovery else None
            if peer:
                return peer.ip, peer.port
            if time.monotonic() >= deadline or not self.discovery:
                raise ConnectionError(f"Agent '{target}' was not found on the network. If a firewall blocks UDP port "
                                      f"{BeekKonDiscovery.BROADCAST_PORT}, use add_peer('{target}', ip, port).")
            await asyncio.sleep(0.1)

    async def request_async(self, target: str, task: str, data: Optional[Dict[str, Any]] = None,
                            timeout: Optional[float] = 30.0, find_timeout: float = 6.0) -> Dict[str, Any]:
        """
        Ask another agent to perform a task. Use this one inside `async` handlers.

        Args:
            timeout: seconds to wait for the answer. None waits as long as it takes, which is
                what you want when a human has to approve something.
            find_timeout: seconds to wait for the agent to appear on the network

        Returns:
            {"success": bool, "data": dict, "error": str or None, "request_id": str}
        """
        host, port = await self._find(target, find_timeout)
        protocol = BeekKonProtocol(self.auth)
        await protocol.connect(host, port, target)
        listener = asyncio.ensure_future(protocol.listen())
        try:
            return (await protocol.send_request(target, task, data or {}, timeout)).payload
        finally:
            await protocol.close()
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)

    def request(self, target: str, task: str, data: Optional[Dict[str, Any]] = None,
                timeout: Optional[float] = 30.0, find_timeout: float = 6.0) -> Dict[str, Any]:
        """Same as request_async(), for normal (non-async) code, including normal handlers."""
        loop = self._loop
        if loop is None:
            raise RuntimeError("Agent not started: call start(blocking=False) first")
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            raise RuntimeError("Inside an async handler, use 'await agent.request_async(...)'")
        return asyncio.run_coroutine_threadsafe(
            self.request_async(target, task, data, timeout, find_timeout), loop).result()
