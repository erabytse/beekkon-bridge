"""End-to-end tests: real agents, real sockets"""

import asyncio
import socket
import threading
import time

import pytest
from beekkon import AuthError, BeekKonAgent, BeekKonDiscovery, BeekKonProtocol
from beekkon import protocol as protocol_module

SECRETS = {n: n * 40 for n in "abc"}


@pytest.fixture
def team():
    """Agents a, b, c on this machine. They all trust each other, without sharing secrets."""
    agents = {n: BeekKonAgent(n, s, port=0, host="127.0.0.1", discovery=False) for n, s in SECRETS.items()}
    for x in agents.values():
        for y in agents.values():
            if x is not y:
                x.trust_agent(y.name, y.public_key)
    yield agents
    for x in agents.values():
        x.stop()


def go(agents):
    for x in agents.values():
        x.start(blocking=False)
    for x in agents.values():
        for y in agents.values():
            x.add_peer(y.name, "127.0.0.1", y.port)
    return agents["a"], agents["b"], agents["c"]


def test_request_and_answers(team):
    @team["b"].handler("double")
    async def double(data):
        return {"n": data["n"] * 2}

    @team["b"].handler("text")
    def text(data):
        return "hello"

    @team["b"].handler("crash")
    def crash(data):
        raise ValueError("bad amount")
    a, _, _ = go(team)
    answer = a.request("b", "double", {"n": 21})
    assert answer["success"] and answer["data"] == {"n": 42}
    assert a.request("b", "text")["data"] == {"result": "hello"}
    assert a.request("b", "crash")["error"] == "bad amount"
    assert "Unknown task" in a.request("b", "nope")["error"]


def test_slow_human_answer(team, monkeypatch):
    """In 1.x a connection silently died after 30 s of quiet, so slow approvals could never arrive."""
    monkeypatch.setattr(protocol_module, "SILENCE_LIMIT", 0.6)
    monkeypatch.setattr(protocol_module, "PING_INTERVAL", 0.15)

    @team["b"].handler("approve")
    def approve(data):
        time.sleep(2)
        return {"approved": True}
    a, _, _ = go(team)
    assert a.request("b", "approve", timeout=None)["data"] == {"approved": True}


def test_two_clients_at_the_same_time(team):
    """In 1.x the second client overwrote the keys of the first."""
    @team["b"].handler("wait")
    def wait(data):
        time.sleep(data["s"])
        return {"s": data["s"]}
    a, _, c = go(team)
    results = {}
    threads = [threading.Thread(target=lambda x=x, s=s: results.update({x.name: x.request("b", "wait", {"s": s})["data"]["s"]}))
               for x, s in ((a, 0.8), (c, 0.1))]
    for t in threads:
        t.start()
        time.sleep(0.2)
    for t in threads:
        t.join(10)
    assert results == {"a": 0.8, "c": 0.1}


def test_chain_from_a_normal_handler(team):
    b, c = team["b"], team["c"]

    @b.handler("chain")
    def chain(data):
        return b.request("c", "leaf")["data"]

    @c.handler("leaf")
    def leaf(data):
        return {"leaf": True}
    a, _, _ = go(team)
    assert a.request("b", "chain")["data"] == {"leaf": True}


def test_chain_from_an_async_handler(team):
    b, c = team["b"], team["c"]

    @b.handler("good")
    async def good(data):
        return (await b.request_async("c", "leaf"))["data"]

    @b.handler("blocking")
    async def blocking(data):
        return b.request("c", "leaf")["data"]

    @c.handler("leaf")
    async def leaf(data):
        return {"leaf": True}
    a, _, _ = go(team)
    assert a.request("b", "good")["data"] == {"leaf": True}
    assert "request_async" in a.request("b", "blocking")["error"]   # explained, instead of a deadlock


def test_clear_errors(team):
    @team["b"].handler("sleep")
    def sleep(data):
        time.sleep(1)
    a, b, _ = go(team)
    with pytest.raises(TimeoutError, match="did not answer 'sleep' within 0.2 s"):
        a.request("b", "sleep", timeout=0.2)
    with pytest.raises(AuthError, match="trust_agent"):
        a.add_peer("stranger", "127.0.0.1", b.port)
        a.request("stranger", "x")
    with pytest.raises(ConnectionError, match="add_peer"):
        a.request("ghost", "x", find_timeout=0)
    b.auth.revoke("a")
    with pytest.raises(AuthError, match="Does it trust"):
        a.request("b", "sleep")
    b.stop()
    with pytest.raises(ConnectionError):
        a.request("b", "sleep")


def test_agent_stopping_midway_is_reported(team):
    @team["b"].handler("sleep")
    async def sleep(data):
        await asyncio.sleep(20)
    a, b, _ = go(team)
    threading.Timer(0.5, b.stop).start()
    start = time.time()
    with pytest.raises(ConnectionError, match="lost before it answered"):
        a.request("b", "sleep", timeout=15)
    assert time.time() - start < 6


def test_impersonation_inside_a_connection(team):
    a, b, _ = go(team)
    seen = []
    b.handlers["x"] = lambda data: seen.append(data)

    async def attack():
        link = BeekKonProtocol(a.auth)
        await link.connect("127.0.0.1", b.port, "b")
        await link._write_message({"type": "request", "source": "c", "payload": {"task": "x", "data": {}}})
        await asyncio.wait_for(link.reader.read(), 5)   # the server hangs up
        await link.close()
    asyncio.run(attack())
    assert seen == []


def test_garbage_does_not_stop_the_server(team):
    team["b"].handler("ok")(lambda data: {"ok": True})
    a, b, _ = go(team)
    for junk in (b"GET / HTTP/1.1\r\n\r\n", b"\xff" * 64, b"\x00\x00\x00\x02\x93\x01", b"\x00\x00\x00\x01\xc0"):
        with socket.create_connection(("127.0.0.1", b.port)) as s:
            s.sendall(junk)
    assert a.request("b", "ok")["success"]


def test_start_problems_are_raised(team):
    a, _, _ = go(team)
    twin = BeekKonAgent("twin", "t" * 40, port=a.port, host="127.0.0.1", discovery=False)
    with pytest.raises(OSError):
        twin.start(blocking=False)
    with pytest.raises(RuntimeError, match="not started"):
        BeekKonAgent("x", "x" * 40, discovery=False).request("a", "t")

    async def inside():
        with pytest.raises(RuntimeError, match="serve"):
            twin.start()
    asyncio.run(inside())


def test_authorize_agent_with_secret_still_works():
    one, two = BeekKonAgent("one", "1" * 40, discovery=False), BeekKonAgent("two", "2" * 40, discovery=False)
    one.authorize_agent("two", "2" * 40)
    assert one.auth.trusted == {"two": two.public_key}


@pytest.mark.parametrize("broadcast", [True, False])
def test_agents_find_each_other_with_udp(broadcast, monkeypatch):
    """Without broadcast (macOS loopback, some firewalls), local multicast has to be enough."""
    if not broadcast:
        monkeypatch.setattr(BeekKonDiscovery, "_targets", lambda self: [])
    x = BeekKonAgent("x", "x" * 40, ["cap"], port=0, host="127.0.0.1")
    y = BeekKonAgent("y", "y" * 40, port=0, host="127.0.0.1")
    x.trust_agent("y", y.public_key)
    y.trust_agent("x", x.public_key)
    x.handler("hi")(lambda data: {"from": "x"})
    x.start(blocking=False)
    y.start(blocking=False)
    try:
        assert y.request("x", "hi", find_timeout=15)["data"] == {"from": "x"}
        assert [p.agent_id for p in y.get_peers("cap")] == ["x"]
    finally:
        x.stop()
        y.stop()
