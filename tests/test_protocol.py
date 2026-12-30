"""
Unit tests for the message model. Network behaviour is tested in test_agent.py.
"""

from beekkon.models import BeekKonMessage


class TestBeekKonMessage:
    def test_message_creation(self):
        msg = BeekKonMessage(type="request", source="a", target="b", payload={"task": "test"})
        assert msg.type == "request"
        assert msg.source == "a"
    
    def test_message_to_dict(self):
        msg = BeekKonMessage(type="event", source="a", target="b", payload={"x": 1})
        data = msg.to_dict()
        assert data["type"] == "event"
    
    def test_message_from_dict(self):
        data = {"type": "event", "source": "a", "target": "b", "payload": {}, "version": 2, "id": "id", "timestamp": 0, "ttl": 3600}
        msg = BeekKonMessage.from_dict(data)
        assert msg.type == "event"
    
    def test_message_is_expired(self):
        import time
        msg = BeekKonMessage(type="request", source="a", target="b", ttl=1)
        msg.timestamp = int(time.time()) - 10
        assert msg.is_expired() is True
