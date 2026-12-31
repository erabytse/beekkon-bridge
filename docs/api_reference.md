# API reference

## BeekKonAgent

`BeekKonAgent(name, secret, capabilities=None, port=8765, host="0.0.0.0", discovery=True)`

`secret` needs at least 32 characters. The identity comes from `name` and `secret` together.

| Member | Description |
|---|---|
| `public_key` | Give it to the agents that should trust this one |
| `trust_agent(name, public_key)` | Trust an agent, in both directions |
| `authorize_agent(name, secret)` | Same, when you hold the other agent's secret |
| `add_peer(name, ip, port)` | Set an address without discovery |
| `@handler(task)` | Register the function for a task |
| `start(blocking=True)` | Start. With `False`, returns once ready |
| `await serve()` | Start inside an existing event loop |
| `stop()` | Stop |
| `request(target, task, data=None, timeout=30, find_timeout=6)` | Ask for a task and wait |
| `await request_async(...)` | Same, for async code |
| `get_peers(capability=None)` | Agents seen on the network, trusted or not |

`request` returns `{"request_id", "success", "data", "error"}`. It raises `AuthError`, `ConnectionError` or `TimeoutError`.

## BeekKonMemory

`BeekKonMemory(db_path="./beekon_memory.db")`

| Method | Description |
|---|---|
| `store(key, value, owner, readers=None, writers=None, ttl=None)` | `False` if the key belongs to another agent |
| `retrieve(key, agent_id)` | Value, or `None` |
| `update(key, value, agent_id)` / `delete(key, agent_id=None)` | `True` if done |
| `list_keys(owner=None)` / `cleanup_expired()` / `close()` | |

## Lower level

| Class | Description |
|---|---|
| `BeekKonAuth(agent_id, secret)` | `public_key`, `trust`, `revoke`, `sign_message`, `verify_signature` |
| `BeekKonProtocol(auth)` | One connection: `await connect(host, port, peer)`, `listen`, `send_request`, `close` |
| `BeekKonServer(auth, host, port)` | `on_connection(callback)`, `start`, `stop` |
| `BeekKonDiscovery(agent_id, capabilities, port, public_key, host)` | `start`, `stop`, `get_peers`, `on_peer_discovered`, `on_peer_lost` |
| `BeekKonCrypto` | Small helpers around PyNaCl |
| `BeekKonRouter` | Pattern-based message routing, for custom servers |
| `BeekKonAPI` | Placeholder, not implemented |
