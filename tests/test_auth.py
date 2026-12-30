"""Identity, trust and session keys"""

import msgpack
import pytest
from beekkon.auth import AuthError, BeekKonAuth, Handshake

A, B, C = "a" * 40, "b" * 40, "c" * 40


def pair():
    a, b = BeekKonAuth("a", A), BeekKonAuth("b", B)
    a.trust("b", b.public_key)
    b.trust("a", a.public_key)
    return a, b


def shake(client, server, peer="b"):
    c, s = Handshake(client), Handshake(server)
    c_session, proof = c.answer(s.prove(c.hello()), peer)
    s_session, name = s.finish(proof)
    return c_session, s_session, name


def test_identity_is_stable_and_personal():
    assert BeekKonAuth("a", A).public_key == BeekKonAuth("a", A).public_key
    assert BeekKonAuth("a", A).public_key != BeekKonAuth("b", A).public_key
    assert BeekKonAuth("a", A).public_key != BeekKonAuth("a", B).public_key


def test_short_secret_is_refused():
    with pytest.raises(ValueError, match="at least 32"):
        BeekKonAuth("a", "short")


@pytest.mark.parametrize("key", ["", "zz", "ab" * 31, "ab" * 33])
def test_bad_public_key_is_refused(key):
    with pytest.raises(ValueError):
        BeekKonAuth("a", A).trust("b", key)


def test_handshake_and_encryption():
    a, b = pair()
    client, server, name = shake(a, b)
    assert name == "a"
    text = "Contrat validé, Vertrag bestätigt, 合同已确认".encode()
    assert server.decrypt(client.encrypt(text)) == text
    assert client.decrypt(server.encrypt(text)) == text
    assert text not in client.encrypt(text)


def test_nothing_secret_travels():
    a, b = pair()
    c, s = Handshake(a), Handshake(b)
    hello = c.hello()
    proof = s.prove(hello)
    _, sealed = c.answer(proof, "b")
    traffic = hello + proof + sealed
    for secret in (A.encode(), B.encode(), a.signing_key.encode(), b.signing_key.encode(), b"\xa1a"):
        assert secret not in traffic


def test_impostor_server_is_refused():
    a, _ = pair()
    with pytest.raises(AuthError, match="could not prove"):
        shake(a, BeekKonAuth("b", C))


def test_impostor_client_is_refused():
    _, b = pair()
    thief = BeekKonAuth("a", C)
    thief.trust("b", b.public_key)
    with pytest.raises(AuthError, match="could not prove"):
        shake(thief, b)


def test_unknown_and_revoked_clients_are_refused():
    a, b = pair()
    b.revoke("a")
    with pytest.raises(AuthError, match="not trusted"):
        shake(a, b)


def test_another_trusted_agent_cannot_answer_instead():
    a, b = pair()
    c = BeekKonAuth("c", C)
    a.trust("c", c.public_key)
    with pytest.raises(AuthError, match="Expected 'b'"):
        shake(a, c)


def test_recorded_proof_cannot_be_reused():
    a, b = pair()
    c, s = Handshake(a), Handshake(b)
    hello = c.hello()
    _, sealed = c.answer(s.prove(hello), "b")
    again = Handshake(b)
    again.prove(hello)
    with pytest.raises(AuthError):
        again.finish(sealed)


def test_tampered_ephemeral_key_is_refused():
    a, b = pair()
    c, s, attacker = Handshake(a), Handshake(b), Handshake(BeekKonAuth("x", C))
    message = msgpack.unpackb(s.prove(c.hello()), raw=False)
    body = msgpack.unpackb(message["body"], raw=False)
    body["eph"] = attacker._ephemeral.public_key.encode()
    with pytest.raises(AuthError):
        c.answer(msgpack.packb({**message, "body": msgpack.packb(body)}), "b")


def test_replayed_altered_and_reordered_messages_are_refused():
    for attack in ("replay", "alter", "reorder"):
        client, server, _ = shake(*pair())
        one, two = client.encrypt(b"one"), client.encrypt(b"two")
        if attack == "replay":
            server.decrypt(one)
            bad = one
        elif attack == "alter":
            bad = bytes([one[0] ^ 1]) + one[1:]
        else:
            bad = two
        with pytest.raises(AuthError):
            server.decrypt(bad)


def test_every_connection_has_its_own_keys():
    a, b = pair()
    c1, _, _ = shake(a, b)
    _, s2, _ = shake(a, b)
    with pytest.raises(AuthError):
        s2.decrypt(c1.encrypt(b"x"))


def test_version_1_is_refused_with_a_clear_message():
    _, b = pair()
    with pytest.raises(AuthError, match="2.x"):
        Handshake(b).prove(msgpack.packb({"type": "hello", "source": "a"}))


def test_signatures():
    a, _ = pair()
    signature = a.sign_message(b"m")
    assert BeekKonAuth.verify_signature(a.public_key, b"m", signature)
    assert not BeekKonAuth.verify_signature(a.public_key, b"n", signature)
    assert not BeekKonAuth.verify_signature(a.public_key, b"m", "zz")
