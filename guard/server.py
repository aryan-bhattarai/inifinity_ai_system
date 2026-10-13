"""
AnalyticsGuard gRPC Server — Scaled Edition
=============================================
Supports:
  - Configurable gRPC ThreadPool workers
  - GPU-accelerated ONNX Runtime sessions (CUDAExecutionProvider)
  - Multi-replica deployment (each replica binds to a unique port)
  - CLI arguments for port override and replica ID

Usage:
  # Single instance on default port 50051:
  python -m guard.server

  # Specific port and replica ID:
  python -m guard.server --port 50052 --replica-id 1

  # Override GPU usage:
  python -m guard.server --use-gpu --cuda-device 0
"""

from concurrent import futures

import grpc
import argparse
import os
import sys
import time

from generated import analytics_guard_pb2, analytics_guard_pb2_grpc
from guard.input_pipeline import InputPipeline
from guard.output_pipeline import OutputPipeline

from dotenv import load_dotenv

# Load guard-specific env first, then fallback to .env
if os.path.exists(".env.guard"):
    load_dotenv(".env.guard")
load_dotenv()

LLM_GUARD_GRPC_TOKEN = os.getenv("LLM_GUARD_GRPC_TOKEN", "")


class AuthInterceptor(grpc.ServerInterceptor):
    """Bearer token authentication interceptor for gRPC."""

    def __init__(self, expected_token: str):
        self.expected_token = expected_token

    def intercept_service(self, continuation, handler_call_details):
        metadata_dict = dict(handler_call_details.invocation_metadata)
        auth_header = metadata_dict.get("authorization", "")

        if (
            not auth_header.startswith("Bearer ")
            or auth_header.split(" ", 1)[1] != self.expected_token
        ):

            def reject(request, context):
                context.abort(
                    grpc.StatusCode.UNAUTHENTICATED, "Invalid or missing token"
                )

            return grpc.unary_unary_rpc_method_handler(reject)

        return continuation(handler_call_details)


class AnalyticsGuardService(analytics_guard_pb2_grpc.AnalyticsGuardServicer):
    """gRPC service implementation with configurable GPU/ONNX workers."""

    def __init__(self, use_gpu: bool = False, cuda_device: int = 0,
                 onnx_intra_threads: int = 4, onnx_inter_threads: int = 2,
                 replica_id: int = 0):
        self.replica_id = replica_id

        # Configure ONNX Runtime session options BEFORE pipeline initialization
        self._configure_onnx_runtime(
            use_gpu=use_gpu,
            cuda_device=cuda_device,
            intra_threads=onnx_intra_threads,
            inter_threads=onnx_inter_threads,
        )

        self.input_pipeline = InputPipeline()
        self.output_pipeline = OutputPipeline()
        print(f"[Replica {self.replica_id}] LLM Guard server initialized "
              f"(GPU={'ON' if use_gpu else 'OFF'}, "
              f"intra_threads={onnx_intra_threads}, "
              f"inter_threads={onnx_inter_threads})")

    def _configure_onnx_runtime(self, use_gpu: bool, cuda_device: int,
                                 intra_threads: int, inter_threads: int):
        """Configure ONNX Runtime global settings for optimal throughput."""
        try:
            import onnxruntime as ort

            # Set global thread counts
            ort.set_default_logger_severity(3)  # WARNING level

            # Set session options defaults that will be picked up by llm_guard
            os.environ["OMP_NUM_THREADS"] = str(intra_threads)
            os.environ["ONNX_INTRA_OP_THREADS"] = str(intra_threads)
            os.environ["ONNX_INTER_OP_THREADS"] = str(inter_threads)

            if use_gpu:
                available_providers = ort.get_available_providers()
                if "CUDAExecutionProvider" in available_providers:
                    os.environ["ONNX_EXECUTION_PROVIDER"] = "CUDAExecutionProvider"
                    os.environ["CUDA_VISIBLE_DEVICES"] = str(cuda_device)
                    print(f"[Replica {self.replica_id}] ONNX Runtime: "
                          f"CUDAExecutionProvider enabled (device={cuda_device})")
                    print(f"[Replica {self.replica_id}] Available providers: "
                          f"{available_providers}")
                else:
                    print(f"[Replica {self.replica_id}] WARNING: "
                          f"CUDAExecutionProvider not available. "
                          f"Available: {available_providers}. Falling back to CPU.")
            else:
                os.environ["ONNX_EXECUTION_PROVIDER"] = "CPUExecutionProvider"
                print(f"[Replica {self.replica_id}] ONNX Runtime: "
                      f"CPUExecutionProvider (intra={intra_threads}, "
                      f"inter={inter_threads})")

        except ImportError:
            print(f"[Replica {self.replica_id}] WARNING: onnxruntime not installed, "
                  f"skipping ONNX configuration.")

    def ScanInput(self, request, context):
        print(f"[Replica {self.replica_id}][INPUT] request_id={request.request_id}")

        result = self.input_pipeline.scan(request.user_query)

        response = analytics_guard_pb2.GuardResponse(
            allowed=result.get("allowed", False),
            sanitized_text=result.get("sanitized_text", ""),
            reason=result.get("reason", ""),
            scanner_results=result.get("scanner_results", {}),
            risk_scores=result.get("risk_scores", {}),
        )

        return response

    def ScanOutput(self, request, context):
        print(f"[Replica {self.replica_id}][OUTPUT] request_id={request.request_id}")

        result = self.output_pipeline.scan(
            prompt=request.user_query,
            output=request.model_output,
        )

        response = analytics_guard_pb2.GuardResponse(
            allowed=result.get("allowed", False),
            sanitized_text=result.get("sanitized_text", ""),
            reason=result.get("reason", ""),
            scanner_results=result.get("scanner_results", {}),
            risk_scores=result.get("risk_scores", {}),
        )

        return response

    def Health(self, request, context):
        return analytics_guard_pb2.HealthResponse(
            healthy=True,
            version="0.2.0",
        )


def parse_args():
    parser = argparse.ArgumentParser(
        description="AnalyticsGuard gRPC Server (Scaled)"
    )
    parser.add_argument(
        "--port", type=int,
        default=int(os.getenv("GUARD_BASE_PORT", "50051")),
        help="Port to bind the gRPC server to (default: 50051)"
    )
    parser.add_argument(
        "--replica-id", type=int, default=0,
        help="Replica identifier for logging (default: 0)"
    )
    parser.add_argument(
        "--grpc-workers", type=int,
        default=int(os.getenv("GUARD_GRPC_WORKERS", "4")),
        help="Number of gRPC ThreadPool workers (default: 4)"
    )
    parser.add_argument(
        "--use-gpu", action="store_true",
        default=os.getenv("GUARD_USE_GPU", "false").lower() == "true",
        help="Enable CUDA GPU execution for ONNX models"
    )
    parser.add_argument(
        "--cuda-device", type=int,
        default=int(os.getenv("GUARD_CUDA_DEVICE", "0")),
        help="CUDA device ID (default: 0)"
    )
    parser.add_argument(
        "--onnx-intra-threads", type=int,
        default=int(os.getenv("GUARD_ONNX_INTRA_OP_THREADS", "4")),
        help="ONNX intra-op parallelism threads (default: 4)"
    )
    parser.add_argument(
        "--onnx-inter-threads", type=int,
        default=int(os.getenv("GUARD_ONNX_INTER_OP_THREADS", "2")),
        help="ONNX inter-op parallelism threads (default: 2)"
    )
    parser.add_argument(
        "--plaintext", action="store_true", default=False,
        help="Run without TLS (for internal network / behind LB)"
    )
    return parser.parse_args()


def serve():
    args = parse_args()

    # Build the gRPC service
    service = AnalyticsGuardService(
        use_gpu=args.use_gpu,
        cuda_device=args.cuda_device,
        onnx_intra_threads=args.onnx_intra_threads,
        onnx_inter_threads=args.onnx_inter_threads,
        replica_id=args.replica_id,
    )

    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=args.grpc_workers),
        interceptors=(AuthInterceptor(expected_token=LLM_GUARD_GRPC_TOKEN),),
    )

    analytics_guard_pb2_grpc.add_AnalyticsGuardServicer_to_server(service, server)

    if args.plaintext:
        # Plaintext mode — used when replicas sit behind an Nginx TLS-terminating LB
        bind_address = f"[::]:{args.port}"
        server.add_insecure_port(bind_address)
        print(f"[Replica {args.replica_id}] Listening on {bind_address} (plaintext)")
    else:
        # TLS mode — original self-signed cert behavior
        try:
            with open("server.key", "rb") as f:
                private_key = f.read()
            with open("server.crt", "rb") as f:
                certification_chain = f.read()
        except FileNotFoundError as e:
            print(f"[Replica {args.replica_id}] ERROR: TLS cert files not found: {e}")
            print(f"  Use --plaintext flag to run without TLS (behind load balancer)")
            sys.exit(1)

        server_credentials = grpc.ssl_server_credentials(
            ((private_key, certification_chain),)
        )
        bind_address = f"[::]:{args.port}"
        server.add_secure_port(bind_address, server_credentials)
        print(f"[Replica {args.replica_id}] Listening on {bind_address} (TLS)")

    server.start()
    print(f"[Replica {args.replica_id}] Analytics Guard gRPC server ready on :{args.port}")

    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        print(f"\n[Replica {args.replica_id}] Shutting down...")
        server.stop(grace=5)


if __name__ == "__main__":
    serve()
