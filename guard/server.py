from concurrent import futures

import grpc

from generated import analytics_guard_pb2, analytics_guard_pb2_grpc
from guard.input_pipeline import InputPipeline
from guard.output_pipeline import OutputPipeline


class AnalyticsGuardService(analytics_guard_pb2_grpc.AnalyticsGuardServicer):
    def __init__(self):
        self.input_pipeline = InputPipeline()
        self.output_pipeline = OutputPipeline()
        print("LLM guard server initialized")

    def ScanInput(self, request, context):
        print(f"[INPUT] request_id={request.request_id}")

        result = self.input_pipeline.scan(request.user_query)

        response = analytics_guard_pb2.GuardResponse(
            allowed=result.get("allowed", False),
            sanitized_text=result.get("sanitized_text", ""),
            reason=result.get("reason", ""),
            scanner_results=result.get("scanner_results", {}),
            risk_scores=result.get("risk_scores", {}),
        )

        response.scanner_results.update(response.scanner_results)
        response.risk_scores.update(response.risk_scores)

        return response


    def ScanOutput(self, request, context):
        print(f"[OUTPUT] request_id={request.request_id}")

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

        response.scanner_results.update(response.scanner_results)
        response.risk_scores.update(response.risk_scores)

        return response


    def Health(self, request, context):
        return analytics_guard_pb2.HealthResponse(
            healthy=True,
            version="0.1.0",
        )


def serve():
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))

    analytics_guard_pb2_grpc.add_AnalyticsGuardServicer_to_server(
        AnalyticsGuardService(),
        server,
    )

    server.add_insecure_port("[::]:50051")

    server.start()

    print("Analytics Guard gRPC server " "listening on :50051")

    server.wait_for_termination()


if __name__ == "__main__":
    serve()
