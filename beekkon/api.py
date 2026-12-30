"""
BeekKon Bridge - REST API (Optional)
HTTP API for remote access to BeekKon agents
"""

from .agent import BeekKonAgent


class BeekKonAPI:
    """
    REST API wrapper for BeekKon agents
    
    NOTE: This is a placeholder for future HTTP API support.
    Currently, agents communicate via TCP protocol only.
    
    Future features:
    - HTTP endpoints for remote control
    - WebSocket for real-time events
    - Authentication tokens
    - Rate limiting
    """
    
    def __init__(self, agent: BeekKonAgent, host: str = "0.0.0.0", port: int = 8080):
        """
        Initialize API server
        
        Args:
            agent: BeekKonAgent instance
            host: Host to bind to
            port: Port to listen on
        """
        self.agent = agent
        self.host = host
        self.port = port
        
        # TODO: Implement HTTP server (Flask/FastAPI)
        print("⚠️  BeekKonAPI is a placeholder. HTTP API not yet implemented.")
        print("   Use agent.request() for TCP communication.")
    
    def start(self):
        """Start API server (placeholder)"""
        print(f"🌐 API server would start on {self.host}:{self.port}")
        print("   Endpoints:")
        print("   - POST /request {target, task, data}")
        print("   - GET /peers")
        print("   - GET /status")
    
    def stop(self):
        """Stop API server (placeholder)"""
        print("🌐 API server stopped")
