import grpc
import uuid
import sys
import os
from typing import Tuple
from app.config import get_settings
from app.logger.console import ConsoleLogger

# Add the generated directory to sys.path temporarily to fix protoc import issues
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "generated"))
try:
    import analytics_guard_pb2
    import analytics_guard_pb2_grpc
finally:
    sys.path.pop(0)

class SecurityException(Exception):
    """Raised when LLM-Guard rejects an input or output."""
    pass

class AnalyticsGuardClient:
    """Singleton gRPC Client to communicate with the remote LLM Guard Server."""
    
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(AnalyticsGuardClient, cls).__new__(cls)
            cls._instance.logger = ConsoleLogger(name="AnalyticsGuardClient")
            cls._instance.settings = get_settings()
            
            # Load the self-signed server certificate (placeholder path)
            try:
                with open("server.crt", "rb") as f:
                    root_cert = f.read()
            except FileNotFoundError:
                cls._instance.logger.warning("server.crt not found! gRPC connection will fail. Please place the generated certificate here.")
                root_cert = b""
                
            ssl_credentials = grpc.ssl_channel_credentials(root_certificates=root_cert)
            
            # Use the token from the .env configuration
            token = cls._instance.settings.LLM_GUARD_GRPC_TOKEN
            token_credentials = grpc.access_token_call_credentials(token)
            
            channel_credentials = grpc.composite_channel_credentials(ssl_credentials, token_credentials)
            
            cls._instance.channel = grpc.secure_channel(
                cls._instance.settings.LLM_GUARD_GRPC_URL, 
                channel_credentials,
                options=(('grpc.ssl_target_name_override', 'localhost'),)
            )
            cls._instance.stub = analytics_guard_pb2_grpc.AnalyticsGuardStub(cls._instance.channel)
        return cls._instance
        
    def scan_input(self, user_query: str) -> Tuple[bool, str, str]:
        """
        Sends the user query to the LLM Guard input pipeline.
        Returns: (allowed: bool, sanitized_text: str, reason: str)
        """
        req_id = str(uuid.uuid4())
        request = analytics_guard_pb2.InputRequest(
            user_query=user_query,
            request_id=req_id
        )
        try:
            response = self.stub.ScanInput(request)
            return response.allowed, response.sanitized_text, response.reason
        except grpc.RpcError as e:
            self.logger.error("gRPC ScanInput Error", metadata={"error": str(e)})
            raise ConnectionError(f"Failed to connect to LLM Guard server: {e.details()}")

    def scan_output(self, user_query: str, model_output: str) -> Tuple[bool, str, str]:
        """
        Sends the model output to the LLM Guard output pipeline.
        Returns: (allowed: bool, sanitized_text: str, reason: str)
        """
        req_id = str(uuid.uuid4())
        request = analytics_guard_pb2.OutputRequest(
            user_query=user_query,
            model_output=model_output,
            request_id=req_id
        )
        try:
            response = self.stub.ScanOutput(request)
            return response.allowed, response.sanitized_text, response.reason
        except grpc.RpcError as e:
            self.logger.error("gRPC ScanOutput Error", metadata={"error": str(e)})
            raise ConnectionError(f"Failed to connect to LLM Guard server: {e.details()}")
