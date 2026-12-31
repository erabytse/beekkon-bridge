"""
BeekKon Bridge - Identity and secure sessions

- An agent's identity is an Ed25519 key pair derived from its name and master secret.
  The same name and secret always give the same key, so nothing has to be stored.
- Other agents only need the PUBLIC key. The master secret never leaves the machine.
- Every connection gets its own keys (X25519), discarded when it closes.
"""

from __future__ import annotations

import hashlib
import os
from typing import Dict

import msgpack
from nacl.bindings import crypto_scalarmult
from nacl.exceptions import CryptoError
from nacl.public import PrivateKey
from nacl.secret import SecretBox
from nacl.signing import SigningKey, VerifyKey

PROTOCOL_VERSION = 2
KDF_ITERATIONS = 210_000


class AuthError(Exception):
    """The peer could not prove who it is, or is not trusted."""


def derive_signing_key(agent_id: str, master_secret: str) -> SigningKey:
    """Derive the agent's Ed25519 key. Deterministic: same name + secret = same key."""
    if len(master_secret) < 32:
        raise ValueError("master_secret must be at least 32 characters")
    seed = hashlib.pbkdf2_hmac(
        "sha512", master_secret.encode("utf-8"), b"beekkon-bridge/2/" + agent_id.encode("utf-8"),
        KDF_ITERATIONS, dklen=32)
    return SigningKey(seed)


class BeekKonAuth:
    """The identity of one agent, and the public keys of the agents it trusts."""

    def __init__(self, agent_id: str, master_secret: str):
        self.agent_id = agent_id
        self.signing_key = derive_signing_key(agent_id, master_secret)
        self.verify_key = self.signing_key.verify_key
        self.trusted: Dict[str, str] = {}

    @property
    def public_key(self) -> str:
        """Public key (hex). Safe to share: this is what other agents need to trust you."""
        return self.verify_key.encode().hex()

    def trust(self, agent_id: str, public_key: str) -> None:
        """Trust an agent, in both directions, by its public key."""
        try:
            raw = bytes.fromhex(public_key)
        except ValueError:
            raw = b""
        if len(raw) != 32:
            raise ValueError("public_key must be 64 hexadecimal characters")
        self.trusted[agent_id] = raw.hex()

    def revoke(self, agent_id: str) -> None:
        """Stop trusting an agent. Applies to new connections."""
        self.trusted.pop(agent_id, None)

    def sign_message(self, message: bytes) -> str:
        return self.signing_key.sign(message).signature.hex()

    @staticmethod
    def verify_signature(public_key: str, message: bytes, signature: str) -> bool:
        try:
            VerifyKey(bytes.fromhex(public_key)).verify(message, bytes.fromhex(signature))
            return True
        except (CryptoError, ValueError, TypeError):
            return False


class SecureSession:
    """
    Keys and counters of ONE connection. Never shared between connections.

    Each direction has its own key, and a message counter is the nonce: a message that is
    altered, replayed, dropped or reordered fails to decrypt.
    """

    def __init__(self, send_key: bytes, receive_key: bytes):
        self._send, self._receive = SecretBox(send_key), SecretBox(receive_key)
        self._sent = self._received = 0

    def encrypt(self, plaintext: bytes) -> bytes:
        sealed = self._send.encrypt(plaintext, self._sent.to_bytes(24, "big")).ciphertext
        self._sent += 1
        return sealed

    def decrypt(self, ciphertext: bytes) -> bytes:
        try:
            plaintext = self._receive.decrypt(ciphertext, self._received.to_bytes(24, "big"))
        except CryptoError:
            raise AuthError("Message altered or replayed") from None
        self._received += 1
        return plaintext


class Handshake:
    """
    Mutual authentication in three messages (see docs/protocol_spec.md).

        client -> server   HELLO   ephemeral key, nonce
        server -> client   PROOF   name, ephemeral key, nonce + signature
        client -> server   (encrypted) name + signature
    """

    def __init__(self, auth: BeekKonAuth):
        self.auth = auth
        self._ephemeral = PrivateKey.generate()
        self._hello = b""

    @staticmethod
    def _transcript(hello: bytes, body: bytes) -> bytes:
        return hashlib.sha256(len(hello).to_bytes(4, "big") + hello + body).digest()

    def _session(self, peer_ephemeral: bytes, transcript: bytes, client: bool) -> SecureSession:
        shared = crypto_scalarmult(self._ephemeral.encode(), peer_ephemeral)
        up, down = (hashlib.blake2b(transcript + label, key=shared, digest_size=32).digest()
                    for label in (b"client->server", b"server->client"))
        return SecureSession(up, down) if client else SecureSession(down, up)

    def _check(self, name: str, role: bytes, transcript: bytes, signature: bytes) -> None:
        key = self.auth.trusted.get(name)
        if key is None:
            raise AuthError(f"Agent '{name}' is not trusted")
        try:
            VerifyKey(bytes.fromhex(key)).verify(role + transcript, signature)
        except (CryptoError, ValueError, TypeError):
            raise AuthError(f"Agent '{name}' could not prove its identity") from None

    # client side
    def hello(self) -> bytes:
        self._hello = msgpack.packb({"v": PROTOCOL_VERSION, "eph": self._ephemeral.public_key.encode(),
                                     "nonce": os.urandom(16)})
        return self._hello

    def answer(self, proof: bytes, expected_peer: str):
        """Check the server, then return (session, encrypted client proof)."""
        message = msgpack.unpackb(proof, raw=False)
        body = msgpack.unpackb(message["body"], raw=False)
        transcript = self._transcript(self._hello, message["body"])
        if body["name"] != expected_peer:
            raise AuthError(f"Expected '{expected_peer}', reached '{body['name']}'")
        self._check(expected_peer, b"beekkon/2 server", transcript, message["sig"])
        session = self._session(body["eph"], transcript, client=True)
        mine = msgpack.packb({"name": self.auth.agent_id, "to": expected_peer,
                              "sig": self.auth.signing_key.sign(b"beekkon/2 client" + transcript).signature})
        return session, session.encrypt(mine)

    # server side
    def prove(self, hello: bytes) -> bytes:
        message = msgpack.unpackb(hello, raw=False)
        if not isinstance(message, dict) or message.get("v") != PROTOCOL_VERSION:
            raise AuthError("Incompatible protocol version: both agents need beekkon-bridge 2.x")
        body = msgpack.packb({"name": self.auth.agent_id, "eph": self._ephemeral.public_key.encode(),
                              "nonce": os.urandom(16)})
        self._server_transcript = self._transcript(hello, body)
        self._server_session = self._session(message["eph"], self._server_transcript, client=False)
        signature = self.auth.signing_key.sign(b"beekkon/2 server" + self._server_transcript).signature
        return msgpack.packb({"body": body, "sig": signature})

    def finish(self, sealed: bytes):
        """Check the client. Returns (session, client name)."""
        message = msgpack.unpackb(self._server_session.decrypt(sealed), raw=False)
        self._check(message["name"], b"beekkon/2 client", self._server_transcript, message["sig"])
        return self._server_session, message["name"]


__all__ = ["AuthError", "BeekKonAuth", "Handshake", "SecureSession", "derive_signing_key"]
