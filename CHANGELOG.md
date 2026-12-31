# Changelog

## 2.0.0

Security release with a new protocol. **2.x agents cannot talk to 1.x agents: upgrade them together.**

### Security

- An eavesdropper can no longer impersonate an agent. In 1.x the `user_id` sent in clear was the authentication key.
- Both sides now prove their identity. In 1.x the client accepted any server.
- Each connection has its own ephemeral keys. Altered, replayed or reordered messages are refused.
- `BeekKonMemory.store()` no longer overwrites an entry owned by another agent.

### Fixed

- Connections stopped listening after 30 seconds of quiet, so a slow answer, such as a human approval, was lost.
- Two simultaneous connections to one agent overwrote each other's keys.
- Calling `request()` inside an `async` handler froze the agent. It now explains what to do.
- Discovery works offline between agents on one machine, and no longer ignores 10.0.x.x and 172.17-19.x.x networks.
- `start(blocking=False)` returns when the agent is ready, and raises if the port is taken.
- The three-agent example completes. It used to deadlock and look for its data in the wrong file.

### Added

- `agent.public_key` and `agent.trust_agent(name, public_key)`: trust without sharing secrets
- `agent.request_async()`, `agent.serve()`, `agent.add_peer()`, `timeout=None`, `host="127.0.0.1"`

### Changed

- The asking agent must also trust the agent it asks.
- `authorize_agent(name, secret)` still works, but prefer `trust_agent()`.
- Normal (non-async) handlers run in their own thread.
- A failed request raises `ConnectionError`, `TimeoutError` or `AuthError`. A missing agent used to raise `ValueError`.
- Messages go to the `beekkon` logger instead of `print`.
- `BeekKonAuth` has a new interface. `BeekKonProtocol.connect()` needs the peer's name and raises instead of returning `False`.
- Status is Beta. Encryption is documented as what it always was, XSalsa20-Poly1305 rather than AES-256-GCM.

### Removed from the repository

- A committed virtual environment of 2,550 files, compiled files and example databases

## 1.1.2 and earlier

First public versions, July 2026. Vulnerable, see [SECURITY.md](SECURITY.md).
