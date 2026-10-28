"""Round-robin gRPC reverse proxy that spreads LLM Guard (AnalyticsGuard) traffic over replicas.

Runs a TLS gRPC server on ``GUARD_LB_PORT`` (default 50050) that implements the same
``AnalyticsGuard`` service as the Guard replicas and forwards ``ScanInput``, ``ScanOutput`` and
``Health`` calls to ``GUARD_REPLICAS`` plaintext upstreams on 127.0.0.1 (ports starting at
``GUARD_BASE_PORT``). ``ScanInput`` and ``ScanOutput`` try each upstream in turn (per-call timeout
15 s) and abort with the last upstream error when all fail. ``Health`` uses a 5 s timeout and
reports healthy with version ``0.2.0-lb`` when the chosen upstream fails, so the balancer itself
stays "up". Request metadata is forwarded unchanged. The TLS key and certificate are read from
``server.key`` and ``server.crt`` in the current working directory.

This is GPU/Guard server infrastructure, not part of the API request path. It touches only local
sockets and files; it does not use the application database or any LLM provider.

Depends on:
    - ``generated`` (``analytics_guard_pb2``, ``analytics_guard_pb2_grpc``): protobuf stubs found
      next to the Guard server code. Note this is not the ``app.security.generated`` package.
    - ``grpc``: server and client channels.
    - ``dotenv``: loads ``.env.guard`` (if present) and ``.env`` before reading the settings.

Used by:
    - ``scripts/launch_replicas.sh`` starts a load balancer module (``guard.load_balancer``) in
      the Guard checkout; this file is a copy or source of that module.
    - Entry point; run manually on the Guard host (``python scripts/load_balancer.py``).

Notes:
    - Environment must be loaded BEFORE importing the stubs and reading the constants, hence the
      late import (``noqa: E402``).
    - Upstream channels are insecure; they must stay on loopback.
"""

import os
import threading
from concurrent import futures

import grpc
from dotenv import load_dotenv

if os.path.exists(".env.guard"):
    load_dotenv(".env.guard")
load_dotenv()

from generated import (  # noqa: E402  (needs .env loaded first)
    analytics_guard_pb2,
    analytics_guard_pb2_grpc,
)

LB_PORT = int(os.getenv("GUARD_LB_PORT", "50050"))
BASE_PORT = int(os.getenv("GUARD_BASE_PORT", "50051"))
REPLICAS = int(os.getenv("GUARD_REPLICAS", "3"))
WORKERS = int(os.getenv("GUARD_GRPC_WORKERS", "10"))

UPSTREAM_PORTS = [BASE_PORT + i for i in range(REPLICAS)]


class LoadBalancerService(analytics_guard_pb2_grpc.AnalyticsGuardServicer):
    """Servicer that forwards each Guard RPC to one of several upstream replicas (round-robin)."""

    def __init__(self, ports):
        """Open an insecure channel and stub to each upstream port on 127.0.0.1."""
        self.ports = ports
        self.upstreams = [f"127.0.0.1:{p}" for p in ports]
        self.channels = [grpc.insecure_channel(u) for u in self.upstreams]
        self.stubs = [analytics_guard_pb2_grpc.AnalyticsGuardStub(c) for c in self.channels]
        self.rr_index = 0
        self.lock = threading.Lock()
        print(f"[LoadBalancer] Initialized with {len(self.stubs)} upstreams: {self.upstreams}")

    def _get_stub(self):
        """Return the next ``(stub, index)`` in round-robin order (thread-safe)."""
        with self.lock:
            idx = self.rr_index % len(self.stubs)
            self.rr_index += 1
            return self.stubs[idx], idx

    def ScanInput(self, request, context):
        """Forward ``ScanInput`` with failover; abort with the last error if all fail."""
        metadata = context.invocation_metadata()
        for attempt in range(len(self.stubs)):
            stub, idx = self._get_stub()
            try:
                return stub.ScanInput(request, metadata=metadata, timeout=15.0)
            except grpc.RpcError as e:
                print(
                    f"[LoadBalancer] Upstream {self.ports[idx]} failed: {e.details()}, trying next..."
                )
                if attempt == len(self.stubs) - 1:
                    context.abort(e.code(), e.details())

    def ScanOutput(self, request, context):
        """Forward ``ScanOutput`` with failover; abort with the last error if all fail."""
        metadata = context.invocation_metadata()
        for attempt in range(len(self.stubs)):
            stub, idx = self._get_stub()
            try:
                return stub.ScanOutput(request, metadata=metadata, timeout=15.0)
            except grpc.RpcError as e:
                print(
                    f"[LoadBalancer] Upstream {self.ports[idx]} failed: {e.details()}, trying next..."
                )
                if attempt == len(self.stubs) - 1:
                    context.abort(e.code(), e.details())

    def Health(self, request, context):
        """Forward ``Health`` to one upstream; report healthy (``0.2.0-lb``) if that call fails."""
        metadata = context.invocation_metadata()
        stub, _ = self._get_stub()
        try:
            return stub.Health(request, metadata=metadata, timeout=5.0)
        except grpc.RpcError:
            return analytics_guard_pb2.HealthResponse(healthy=True, version="0.2.0-lb")


def serve():
    """Start the TLS gRPC balancer and block until termination (Ctrl+C stops with a 3 s grace)."""
    with open("server.key", "rb") as f:
        private_key = f.read()
    with open("server.crt", "rb") as f:
        cert_chain = f.read()

    server_creds = grpc.ssl_server_credentials(((private_key, cert_chain),))
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=WORKERS))
    analytics_guard_pb2_grpc.add_AnalyticsGuardServicer_to_server(
        LoadBalancerService(UPSTREAM_PORTS), server
    )

    bind_addr = f"[::]:{LB_PORT}"
    server.add_secure_port(bind_addr, server_creds)
    server.start()
    print(f"[LoadBalancer] Listening on {bind_addr} (TLS), forwarding to {UPSTREAM_PORTS}")
    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        server.stop(grace=3)


if __name__ == "__main__":
    serve()
