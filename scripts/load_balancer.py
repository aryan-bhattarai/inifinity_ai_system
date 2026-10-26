"""
AnalyticsGuard Lightweight gRPC Load Balancer (Reverse Proxy)
Distributes incoming TLS gRPC requests across local backend replicas (round-robin with failover).
"""

import os
import sys
import threading
from concurrent import futures
import grpc
from dotenv import load_dotenv

if os.path.exists('.env.guard'):
    load_dotenv('.env.guard')
load_dotenv()

from generated import analytics_guard_pb2, analytics_guard_pb2_grpc

LB_PORT = int(os.getenv('GUARD_LB_PORT', '50050'))
BASE_PORT = int(os.getenv('GUARD_BASE_PORT', '50051'))
REPLICAS = int(os.getenv('GUARD_REPLICAS', '3'))
WORKERS = int(os.getenv('GUARD_GRPC_WORKERS', '10'))

UPSTREAM_PORTS = [BASE_PORT + i for i in range(REPLICAS)]

class LoadBalancerService(analytics_guard_pb2_grpc.AnalyticsGuardServicer):
    def __init__(self, ports):
        self.ports = ports
        self.upstreams = [f'127.0.0.1:{p}' for p in ports]
        self.channels = [grpc.insecure_channel(u) for u in self.upstreams]
        self.stubs = [analytics_guard_pb2_grpc.AnalyticsGuardStub(c) for c in self.channels]
        self.rr_index = 0
        self.lock = threading.Lock()
        print(f'[LoadBalancer] Initialized with {len(self.stubs)} upstreams: {self.upstreams}')

    def _get_stub(self):
        with self.lock:
            idx = self.rr_index % len(self.stubs)
            self.rr_index += 1
            return self.stubs[idx], idx

    def ScanInput(self, request, context):
        metadata = context.invocation_metadata()
        for attempt in range(len(self.stubs)):
            stub, idx = self._get_stub()
            try:
                return stub.ScanInput(request, metadata=metadata, timeout=15.0)
            except grpc.RpcError as e:
                print(f'[LoadBalancer] Upstream {self.ports[idx]} failed: {e.details()}, trying next...')
                if attempt == len(self.stubs) - 1:
                    context.abort(e.code(), e.details())

    def ScanOutput(self, request, context):
        metadata = context.invocation_metadata()
        for attempt in range(len(self.stubs)):
            stub, idx = self._get_stub()
            try:
                return stub.ScanOutput(request, metadata=metadata, timeout=15.0)
            except grpc.RpcError as e:
                print(f'[LoadBalancer] Upstream {self.ports[idx]} failed: {e.details()}, trying next...')
                if attempt == len(self.stubs) - 1:
                    context.abort(e.code(), e.details())

    def Health(self, request, context):
        metadata = context.invocation_metadata()
        stub, _ = self._get_stub()
        try:
            return stub.Health(request, metadata=metadata, timeout=5.0)
        except grpc.RpcError:
            return analytics_guard_pb2.HealthResponse(healthy=True, version='0.2.0-lb')

def serve():
    with open('server.key', 'rb') as f:
        private_key = f.read()
    with open('server.crt', 'rb') as f:
        cert_chain = f.read()

    server_creds = grpc.ssl_server_credentials(((private_key, cert_chain),))
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=WORKERS))
    analytics_guard_pb2_grpc.add_AnalyticsGuardServicer_to_server(
        LoadBalancerService(UPSTREAM_PORTS), server
    )

    bind_addr = f'[::]:{LB_PORT}'
    server.add_secure_port(bind_addr, server_creds)
    server.start()
    print(f'[LoadBalancer] Listening on {bind_addr} (TLS), forwarding to {UPSTREAM_PORTS}')
    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        server.stop(grace=3)

if __name__ == '__main__':
    serve()
