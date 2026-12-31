"""
BeekKon Bridge - P2P Discovery via UDP Broadcast
Custom implementation - no external dependencies
Agents automatically discover each other on the local network
"""

import json
import logging
import socket
import threading
import time
from typing import Dict, List, Optional, Callable
from dataclasses import dataclass, field


log = logging.getLogger("beekkon")


@dataclass
class PeerInfo:
    """Information about a discovered peer"""
    agent_id: str
    ip: str
    port: int
    capabilities: List[str]
    public_key: str
    last_seen: float = field(default_factory=time.time)
    trust_score: float = 0.5
    
    def is_alive(self, timeout: int = 30) -> bool:
        """Check if peer is still active"""
        return (time.time() - self.last_seen) < timeout


class BeekKonDiscovery:
    """
    P2P discovery for AI agents using UDP broadcast
    Agents announce their capabilities and discover others automatically
    """
    
    BROADCAST_PORT = 37020  # Standard broadcast port for BeekKon
    ANNOUNCE_INTERVAL = 2.0  # seconds between announcements
    BUFFER_SIZE = 4096
    LOCAL_GROUP = "239.255.37.20"  # multicast, sent on loopback only: works on every OS, even offline
    
    def __init__(
        self,
        agent_id: str,
        capabilities: List[str],
        port: int = 8765,
        public_key: str = "",
        host: str = "0.0.0.0"
    ):
        self.agent_id = agent_id
        self.capabilities = capabilities
        self.port = port
        self.public_key = public_key
        self.host = host
        
        self.peers: Dict[str, PeerInfo] = {}
        self.lock = threading.Lock()
        
        # Callbacks
        self.on_peer_discovered: Optional[Callable[[PeerInfo], None]] = None
        self.on_peer_lost: Optional[Callable[[str], None]] = None
        
        # Threads
        self._announce_thread: Optional[threading.Thread] = None
        self._listen_thread: Optional[threading.Thread] = None
        self._running = False
        
        # Sockets
        self._announce_socket: Optional[socket.socket] = None
        self._local_socket: Optional[socket.socket] = None
        self._listen_socket: Optional[socket.socket] = None
    
    def _get_local_ip(self) -> str:
        """Get local IP address"""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "127.0.0.1"
    
    def _targets(self) -> List[str]:
        """Broadcast addresses. Agents on this machine are reached separately, see _announce_locally."""
        targets = ["127.255.255.255"] if self._on_loopback() else []
        if not self.host.startswith("127."):
            local = self._get_local_ip()
            targets.append("255.255.255.255")
            if not local.startswith("127."):
                targets.append(local.rsplit(".", 1)[0] + ".255")
        return targets

    def _on_loopback(self) -> bool:
        """False when the agent listens on one network address only: 127.0.0.1 would not reach it."""
        return self.host in ("", "0.0.0.0") or self.host.startswith("127.")

    def _announce_locally(self, data: bytes):
        """
        Reach every agent on this machine.

        Broadcasting on loopback does nothing on macOS, and a plain packet to 127.0.0.1 reaches
        only one of the agents sharing the port. Multicast reaches all of them.
        """
        self._local_socket.sendto(data, (self.LOCAL_GROUP, self.BROADCAST_PORT))

    def _build_announcement(self) -> dict:
        """Build announcement message"""
        return {
            "type": "announce",
            "agent_id": self.agent_id,
            "ip": self._get_local_ip(),
            "port": self.port,
            "capabilities": self.capabilities,
            "public_key": self.public_key,
            "timestamp": time.time()
        }
    
    def _announce_loop(self):
        """Periodically broadcast announcements"""
        while self._running:
            data = json.dumps(self._build_announcement()).encode("utf-8")
            try:
                if self._on_loopback():
                    self._announce_locally(data)
            except OSError as e:
                log.debug("Cannot announce on this machine: %s", e)
            for target in self._targets():
                try:
                    self._announce_socket.sendto(data, (target, self.BROADCAST_PORT))
                except OSError as e:   # e.g. no network: the other targets still work
                    log.debug("Cannot announce to %s: %s", target, e)
            for _ in range(int(self.ANNOUNCE_INTERVAL * 10)):
                if not self._running:
                    break
                time.sleep(0.1)

    def _listen_loop(self):
        """Listen for announcements from other agents"""
        self._listen_socket.settimeout(0.5)
        while self._running:
            try:
                data, address = self._listen_socket.recvfrom(self.BUFFER_SIZE)
            except socket.timeout:
                continue
            except OSError as e:
                if self._running:
                    log.debug("Discovery: %s", e)
                    time.sleep(0.1)
                continue
            try:
                message = json.loads(data.decode("utf-8"))
                if message.get("type") == "announce" and message.get("agent_id") != self.agent_id:
                    # The packet's real origin, not the address it claims: always reachable from here.
                    self._process_announcement({**message, "ip": address[0]})
            except (ValueError, AttributeError, TypeError):
                pass   # not one of ours

    def _process_announcement(self, msg: dict):
        """Process a received announcement"""
        agent_id, port = msg.get("agent_id"), msg.get("port")
        if not isinstance(agent_id, str) or not agent_id or not isinstance(port, int) or not 0 < port < 65536:
            return
        
        peer = PeerInfo(
            agent_id=agent_id,
            ip=msg.get("ip", ""),
            port=port,
            capabilities=list(msg.get("capabilities") or []),
            public_key=str(msg.get("public_key", "")),
            last_seen=time.time()
        )
        
        with self.lock:
            is_new = agent_id not in self.peers
            self.peers[agent_id] = peer
        
        if is_new and self.on_peer_discovered:
            try:
                self.on_peer_discovered(peer)
            except Exception as e:
                log.warning("Discovery callback failed: %r", e)
    
    def start(self):
        """Start discovery service"""
        if self._running:
            return
        
        self._running = True
        
        # Create announce socket (UDP, broadcast enabled)
        self._announce_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._announce_socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        
        # Create listen socket (UDP, bound to broadcast port)
        self._listen_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._listen_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        
        # Windows needs SO_REUSEADDR differently
        try:
            self._listen_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except (AttributeError, OSError):
            pass  # Not supported on all platforms
        
        self._listen_socket.bind(("", self.BROADCAST_PORT))

        # Agents on this machine: multicast that never leaves loopback
        loopback = socket.inet_aton("127.0.0.1")
        self._local_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._local_socket.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, loopback)
            self._local_socket.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 0)
            self._local_socket.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
            self._listen_socket.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                                           socket.inet_aton(self.LOCAL_GROUP) + loopback)
        except OSError as e:
            log.debug("Local multicast is not available: %s", e)
        
        # Start threads
        self._announce_thread = threading.Thread(target=self._announce_loop, daemon=True)
        self._listen_thread = threading.Thread(target=self._listen_loop, daemon=True)
        self._announce_thread.start()
        self._listen_thread.start()
    
    def stop(self):
        """Stop discovery service"""
        self._running = False
        
        # Wait for threads
        if self._announce_thread:
            self._announce_thread.join(timeout=2.0)
        if self._listen_thread:
            self._listen_thread.join(timeout=2.0)
        
        for sock in (self._announce_socket, self._local_socket, self._listen_socket):
            if sock:
                sock.close()

        self._local_socket = None
        self._announce_socket = None
        self._listen_socket = None
        self._announce_thread = None
        self._listen_thread = None
    
    def get_peers(self, capability: Optional[str] = None) -> List[PeerInfo]:
        """Get list of discovered peers"""
        with self.lock:
            peers = list(self.peers.values())
        
        if capability:
            peers = [p for p in peers if capability in p.capabilities]
        
        peers = [p for p in peers if p.is_alive()]
        return peers
    
    def get_peer(self, agent_id: str) -> Optional[PeerInfo]:
        """Get a specific peer by agent_id"""
        with self.lock:
            peer = self.peers.get(agent_id)
            if peer and peer.is_alive():
                return peer
        return None
    
    def update_trust_score(self, agent_id: str, score: float):
        """Update trust score for a peer"""
        with self.lock:
            if agent_id in self.peers:
                self.peers[agent_id].trust_score = max(0.0, min(1.0, score))
    
    def refresh_peers(self):
        """Remove dead peers (not seen for >30s)"""
        with self.lock:
            dead_peers = [
                agent_id for agent_id, peer in self.peers.items()
                if not peer.is_alive()
            ]
            for agent_id in dead_peers:
                del self.peers[agent_id]
                if self.on_peer_lost:
                    try:
                        self.on_peer_lost(agent_id)
                    except Exception:
                        pass
