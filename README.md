<div align="center">
<img width="920" alt="BeekKon-Bridge" src="https://github.com/user-attachments/assets/95f8e334-7b6a-4e66-aebd-49cd664d3abc" />

**Let your AI agents work together on your own network. No cloud, no broker, no accounts.**

[![CI](https://github.com/erabytse/beekkon-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/erabytse/beekkon-bridge/actions/workflows/ci.yml)
[![PyPI](https://badge.fury.io/py/beekkon-bridge.svg)](https://pypi.org/project/beekkon-bridge/)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
</div>

BeekKon Bridge is a small Python library. An agent on one computer finds an agent on another, both prove who they are, and one asks the other to do a task over an encrypted connection.

- **Local:** agents find each other on the network and talk directly.
- **Trusted:** only agents whose public key you accepted can connect, in either direction.
- **Encrypted:** every connection has its own keys.
- **Patient:** an answer can take milliseconds, or hours if a human has to approve.
- **Small:** two dependencies, PyNaCl and msgpack.

> **Upgrading from 1.x?** Versions up to 1.1.2 have security flaws: an eavesdropper could impersonate an agent. Please upgrade every agent; see the [changelog](CHANGELOG.md).

## Install

```bash
pip install beekkon-bridge
```

## Two agents in two minutes

**1. Get each agent's public key.** The secret stays on the agent's machine; the public key is safe to share.

```python
from beekkon import BeekKonAgent

print(BeekKonAgent("accounting", secret="accounting-private-secret-of-32-chars-min").public_key)
print(BeekKonAgent("crm", secret="crm-private-secret-of-at-least-32-chars").public_key)
```

**2. The agent that does the work**

```python
from beekkon import BeekKonAgent

agent = BeekKonAgent("accounting", secret="accounting-private-secret-of-32-chars-min",
                     capabilities=["create_invoice"], port=8765)
agent.trust_agent("crm", "PUBLIC KEY OF CRM")

@agent.handler("create_invoice")
def create_invoice(data):
    return {"total": data["amount"] * 1.2}

agent.start()
```

**3. The agent that asks**

```python
from beekkon import BeekKonAgent

agent = BeekKonAgent("crm", secret="crm-private-secret-of-at-least-32-chars", port=8766)
agent.trust_agent("accounting", "PUBLIC KEY OF ACCOUNTING")
agent.start(blocking=False)

print(agent.request("accounting", "create_invoice", {"amount": 100}))
# {'request_id': '...', 'success': True, 'data': {'total': 120.0}, 'error': None}

agent.stop()
```

In real use, read secrets from an environment variable, not from the code.

## Good to know

| You want to | Do this |
|---|---|
| Wait for a human | `agent.request(..., timeout=None)` |
| Call another agent inside an `async` handler | `await agent.request_async(...)` |
| Work when a firewall blocks UDP 37020 | `agent.add_peer("accounting", "192.168.1.20", 8765)` |
| Accept only this computer | `BeekKonAgent(..., host="127.0.0.1")` |
| Run inside your own event loop | `await agent.serve()` |
| See what happens | `logging.basicConfig(level="INFO")` |

## Example: three agents onboard a client

```bash
python examples/agent_comptable.py     # terminal 1
python examples/agent_juridique.py     # terminal 2
python examples/agent_crm.py           # terminal 3
python examples/run_workflow.py        # terminal 4
```

<img width="820" height="320" alt="The three agents completing the workflow" src="https://github.com/user-attachments/assets/9e8d3557-e323-43d2-830b-20a9628425f7" />

## When to use something else

[A2A](https://a2a-protocol.org) is the open standard for agents from different vendors, and [MCP](https://modelcontextprotocol.io) connects agents to tools. Choose them if you need interoperability. BeekKon Bridge is for agents that you run yourself, on a network that you control, when you want something you can read in an hour. It does not speak A2A or MCP today.

## Security

Ed25519 identities, ephemeral X25519 keys and XSalsa20-Poly1305 encryption, all from libsodium. The handshake is described in the [protocol specification](docs/protocol_spec.md), including what it does not protect against. **It has not been reviewed by an independent expert.** To report a problem, see [SECURITY.md](SECURITY.md).

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

[API reference](docs/api_reference.md) · [Protocol](docs/protocol_spec.md) · [Changelog](CHANGELOG.md) · MIT License · [erabytse](https://erabytse.github.io/)
