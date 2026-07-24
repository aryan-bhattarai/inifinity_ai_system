import sys
from app.config import get_settings
from app.logger.console import ConsoleLogger
from app.metrics.collector import MetricsCollector
from app.metrics.token_budget import TokenBudgetService
from app.llm.service import LLMService
from app.llm.middleware import LLMMetricsMiddleware
from app.security.pipeline import SecurityPipeline
from app.validator.output import OutputValidator

def main():
    print("\n" + "="*50)
    print(" INFINITY AI SYSTEM - SANITY CHECK DEMO ")
    print("="*50 + "\n")

    # 1. Initialize Subsystems
    logger = ConsoleLogger()
    logger.info("Initializing subsystems...")
    
    metrics = MetricsCollector()
    token_budget = TokenBudgetService(max_token_budget=5000)
    
    llm_service = LLMService(logger=logger)
    llm_middleware = LLMMetricsMiddleware(
        service=llm_service, 
        metrics=metrics, 
        token_budget=token_budget
    )
    
    security = SecurityPipeline()
    validator = OutputValidator()

    # 2. Accept User Input
    prompt = "Give me a very short 2-sentence summary of what SQL is used for."
    logger.info(f"User Prompt: '{prompt}'")
    
    # 3. Security Sanitization
    logger.info("Running Security Pipeline...")
    try:
        sanitized_input = security.process(prompt)
        if sanitized_input.is_injection_detected:
            logger.error("Input failed security checks!")
            sys.exit(1)
        logger.info("Security checks passed.")
    except Exception as e:
        logger.error(f"Security error: {e}")
        sys.exit(1)

    # 4. LLM Generation via Middleware
    logger.info(f"Invoking LLM via {llm_service.settings.PRIMARY_LLM_PROVIDER} API...")
    try:
        response = llm_middleware.generate(
            prompt=sanitized_input.sanitized_input,
            system_prompt="You are an enterprise AI assistant. Be concise."
        )
        logger.info(f"LLM Response Received (from {response.provider} / {response.model_name})")
    except Exception as e:
        logger.error(f"LLM Generation failed: {e}")
        sys.exit(1)

    # 5. Output Validation
    logger.info("Validating and Sanitizing LLM Output...")
    try:
        is_valid = validator.validate(response.content)
        if not is_valid:
            logger.warning("Output validation failed. LLM returned empty response.")
            sys.exit(1)
        sanitized_output = validator.sanitizeOutput(response.content)
    except Exception as e:
        logger.error(f"Validation error: {e}")
        sys.exit(1)

    # 6. Display Result & Telemetry
    print("\n" + "-"*50)
    print(f"FINAL OUTPUT:\n{sanitized_output}")
    print("-"*50 + "\n")
    
    summary = metrics.getSummary()
    logger.info("TELEMETRY & METRICS:")
    print(f" - API Request Count: {summary.counters.get('request_count', 0)}")
    
    if "llm_response_time" in summary.timings:
        print(f" - LLM Response Time: {summary.timings['llm_response_time']['avg_ms']} ms")
        
    print(f" - Total Tokens Used: {token_budget.total_tokens}")
    print(f" - System RAM Usage: {summary.gauges['memory_usage_mb']} MB ({summary.gauges['memory_usage_percent']}%)")
    print("\nSanity check completed successfully!")

if __name__ == "__main__":
    main()
