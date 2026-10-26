import os
import sys
import uuid

import grpc

from app.config import get_settings
from app.logger.console import ConsoleLogger

# Add the generated directory to sys.path temporarily to fix protoc import issues
sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "generated")
)
try:
    import analytics_guard_pb2
    import analytics_guard_pb2_grpc
finally:
    sys.path.pop(0)


class SecurityException(Exception):
    """Raised when LLM-Guard rejects an input or output."""


class AnalyticsGuardClient:
    """Singleton gRPC Client to communicate with the remote LLM Guard Server."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance.logger = ConsoleLogger(name="AnalyticsGuardClient")
            cls._instance.settings = get_settings()

            # Load the self-signed server certificate
            cert_path = getattr(cls._instance.settings, "LLM_GUARD_CERT_PATH", "server.crt")
            try:
                with open(cert_path, "rb") as f:
                    root_cert = f.read()
            except FileNotFoundError:
                # Check repo root
                repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                fallback_path = os.path.join(repo_root, "server.crt")
                if os.path.exists(fallback_path):
                    with open(fallback_path, "rb") as f:
                        root_cert = f.read()
                else:
                    cls._instance.logger.warning(
                        f"server.crt not found at '{cert_path}' or '{fallback_path}'! gRPC connection will fail."
                    )
                    root_cert = b""

            ssl_credentials = grpc.ssl_channel_credentials(root_certificates=root_cert)

            # Use the token from the .env configuration
            token = cls._instance.settings.LLM_GUARD_GRPC_TOKEN
            token_credentials = grpc.access_token_call_credentials(token)

            channel_credentials = grpc.composite_channel_credentials(
                ssl_credentials, token_credentials
            )

            cls._instance.channel = grpc.secure_channel(
                cls._instance.settings.LLM_GUARD_GRPC_URL,
                channel_credentials,
                options=(("grpc.ssl_target_name_override", "localhost"),),
            )
            cls._instance.timeout = float(
                getattr(cls._instance.settings, "LLM_GUARD_GRPC_TIMEOUT", 5.0)
            )
            cls._instance.stub = analytics_guard_pb2_grpc.AnalyticsGuardStub(
                cls._instance.channel
            )
        return cls._instance

    def scan_input(
        self, user_query: str, timeout: float | None = None
    ) -> tuple[bool, str, str]:
        """
        Sends the user query to the LLM Guard input pipeline.
        Returns: (allowed: bool, sanitized_text: str, reason: str)
        """
        req_id = str(uuid.uuid4())
        request = analytics_guard_pb2.InputRequest(
            user_query=user_query, request_id=req_id
        )
        call_timeout = float(timeout if timeout is not None else self.timeout)
        try:
            response = self.stub.ScanInput(request, timeout=call_timeout)
            return response.allowed, response.sanitized_text, response.reason
        except grpc.RpcError as e:
            code = e.code() if hasattr(e, "code") else None
            details = e.details() if hasattr(e, "details") else str(e)
            if code == grpc.StatusCode.DEADLINE_EXCEEDED:
                self.logger.error(
                    "gRPC ScanInput Timeout",
                    metadata={"error": f"Request exceeded deadline of {call_timeout}s"},
                )
                raise TimeoutError(
                    f"LLM Guard ScanInput timed out after {call_timeout}s"
                )
            self.logger.error("gRPC ScanInput Error", metadata={"error": str(e)})
            raise ConnectionError(
                f"Failed to connect to LLM Guard server: {details}"
            )

    def scan_output(
        self, user_query: str, model_output: str, timeout: float | None = None
    ) -> tuple[bool, str, str]:
        """
        Sends the model output to the LLM Guard output pipeline.
        Returns: (allowed: bool, sanitized_text: str, reason: str)
        """
        req_id = str(uuid.uuid4())
        request = analytics_guard_pb2.OutputRequest(
            user_query=user_query, model_output=model_output, request_id=req_id
        )
        call_timeout = float(timeout if timeout is not None else self.timeout)
        try:
            response = self.stub.ScanOutput(request, timeout=call_timeout)
            return response.allowed, response.sanitized_text, response.reason
        except grpc.RpcError as e:
            code = e.code() if hasattr(e, "code") else None
            details = e.details() if hasattr(e, "details") else str(e)
            if code == grpc.StatusCode.DEADLINE_EXCEEDED:
                self.logger.error(
                    "gRPC ScanOutput Timeout",
                    metadata={"error": f"Request exceeded deadline of {call_timeout}s"},
                )
                raise TimeoutError(
                    f"LLM Guard ScanOutput timed out after {call_timeout}s"
                )
            self.logger.error("gRPC ScanOutput Error", metadata={"error": str(e)})
            raise ConnectionError(
                f"Failed to connect to LLM Guard server: {details}"
            )
