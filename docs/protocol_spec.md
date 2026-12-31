# Protocol specification, version 2

## Discovery (UDP, port 37020)

Every 2 seconds an agent broadcasts this JSON on the local network. It also sends it to multicast group 239.255.37.20 on loopback, for agents on the same machine:

```json
{"type": "announce", "agent_id": "accounting", "ip": "192.168.1.10", "port": 8765,
 "capabilities": ["create_invoice"], "public_key": "hex", "timestamp": 1234567890.1}
```

Receivers use the packet's source address, not the `ip` field. An agent disappears after 30 seconds of silence. **Announcements are hints and are not authenticated.** Trust comes only from the handshake.

## Identity

`seed = PBKDF2-HMAC-SHA512(secret, "beekkon-bridge/2/" + name, 210000 iterations, 32 bytes)` gives an Ed25519 key pair. Each agent keeps a list of trusted names and public keys.

## Handshake (TCP)

Every frame is a 4-byte big-endian length followed by MessagePack data. Handshake frames are limited to 8 KB.

| | Direction | Content |
|---|---|---|
| 1 | client to server | `{v: 2, eph, nonce}` |
| 2 | server to client | `{body, sig}` where `body = {name, eph, nonce}` |
| 3 | client to server, encrypted | `{name, to, sig}` |
| 4 | server to client, encrypted | `{type: "welcome"}` |

- `transcript = SHA-256(length(1) + 1 + body)`
- The server signs `"beekkon/2 server" + transcript`, the client `"beekkon/2 client" + transcript`.
- `shared = X25519(eph, eph)`. Keys are `BLAKE2b-256(key=shared, transcript + "client->server")` and `"server->client"`.
- Each side checks the signature against the public key it already trusts for that name. The client also checks that it reached the name it asked for.

## Messages

After the handshake, each frame is encrypted with XSalsa20-Poly1305. The nonce is a 24-byte counter per direction, so an altered, replayed, missing or reordered frame closes the connection. The limit is 10 MB.

```json
{"version": 2, "type": "request", "id": "uuid", "timestamp": 1234567890, "source": "crm",
 "target": "accounting", "payload": {"task": "create_invoice", "data": {}}, "ttl": 3600}
```

An answer has type `response` and payload `{request_id, success, data, error}`. `source` must be the authenticated peer. A `ping` is sent every 15 seconds; 50 seconds without any frame closes the connection.

## What this does not protect against

- **A stolen secret:** its holder is that agent. Past traffic stays unreadable, because session keys are ephemeral.
- **A trusted agent that misbehaves:** trust is per agent, not per task.
- **Traffic analysis:** names, ports and capabilities are announced in clear, and the server's name is visible in the handshake.
- **Denial of service:** false announcements can hide an agent. Use `add_peer()` where this matters.
- **A weak secret:** the public key allows offline guessing. Use a random secret.
