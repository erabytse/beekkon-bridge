# Quick start

Follow [Two agents in two minutes](../README.md#two-agents-in-two-minutes) first. This page covers what comes next.

## Normal or async handlers

```python
@agent.handler("summarise")
def summarise(data):                      # runs in its own thread: a slow model is fine
    other = agent.request("legal", "check", data)
    return {"ok": other["success"]}

@agent.handler("summarise_async")
async def summarise_async(data):
    other = await agent.request_async("legal", "check", data)
    return {"ok": other["success"]}
```

A handler returns a dictionary. Anything else is wrapped as `{"result": ...}`. If it raises, the caller receives `success: False` and the error text.

## Waiting for a human

```python
answer = agent.request("legal", "approve_contract", contract, timeout=None)
```

The connection is kept alive while the other agent works. If that agent stops, `request` raises `ConnectionError`; the request is not stored and must be sent again.

## Errors

| Exception | Meaning |
|---|---|
| `AuthError` | One side does not trust the other, or an identity is false |
| `ConnectionError` | The agent was not found, cannot be reached, or stopped before answering |
| `TimeoutError` | No answer within `timeout` seconds |

## Agents do not find each other

1. Both must be on the same network segment. Broadcasts do not cross routers or most VPNs.
2. On Windows, allow Python on private networks, or open UDP port 37020 and the agent's TCP port.
3. Otherwise give the address yourself: `agent.add_peer("legal", "192.168.1.20", 8766)`.

## Shared memory

```python
from beekkon import BeekKonMemory

memory = BeekKonMemory("./shared.db")
memory.store("contract_1", {"amount": 100}, owner="legal", readers=["accounting"], ttl=86400)
memory.retrieve("contract_1", "accounting")
memory.close()
```

Agents must run on the same machine to share the file. The reader and writer lists help cooperating agents; they do not protect against a program that opens the file directly.
