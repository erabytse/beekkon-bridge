"""
BeekKon Bridge - Secure peer-to-peer requests between AI agents on a local network
"""

__version__ = "2.0.0"
__author__ = "erabytse"

from .agent import BeekKonAgent
from .api import BeekKonAPI
from .auth import AuthError, BeekKonAuth
from .crypto import BeekKonCrypto
from .discovery import BeekKonDiscovery, PeerInfo
from .memory import BeekKonMemory, MemoryEntry
from .models import BeekKonMessage, MessageType
from .protocol import BeekKonProtocol, BeekKonServer
from .router import BeekKonRouter, Route

__all__ = [
    "AuthError", "BeekKonAPI", "BeekKonAgent", "BeekKonAuth", "BeekKonCrypto", "BeekKonDiscovery", "BeekKonMemory",
    "BeekKonMessage", "BeekKonProtocol", "BeekKonRouter", "BeekKonServer", "MemoryEntry", "MessageType", "PeerInfo",
    "Route",
]
