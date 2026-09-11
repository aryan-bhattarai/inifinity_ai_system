import json
from typing import Any
from collections import defaultdict
from langchain_core.messages import ToolMessage
from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.plotting.graph_factory import GraphFactory

logger = ConsoleLogger(name="LangGraph_nodes")

def graphing_node(state: AgentState) -> dict[str, Any]:
    query_tag = state.get("query_tag", {})
    suggested_chart = query_tag.get("suggested_chart", "None")
    
    if suggested_chart.lower() == "none" or not suggested_chart:
        return {}

    messages = state.get("messages", [])
    raw_data = None
    
    for msg in reversed(messages):
        if isinstance(msg, ToolMessage):
            raw_data = msg.content
            break
            
    if not raw_data:
        return {}

    try:
        parsed_data = json.loads(raw_data)
        if not parsed_data or (isinstance(parsed_data, dict) and "error" in parsed_data):
            return {}
            
        # Deterministic parsing of COPOMIS SQL JSON output
        # Usually a list of dicts.
        if not isinstance(parsed_data, list):
            parsed_data = [parsed_data]
            
        chart_type = suggested_chart.lower()
        title = "Analytical Chart"
        x_label = ""
        y_label = "Amount"
        
        # We need to map data to series based on branch_name or metric_name
        series_map = defaultdict(lambda: {"x": [], "y": []})
        
        for row in parsed_data:
            # Determine grouping name
            name = row.get("branch_name", row.get("metric_name", "Value"))
            if "head_name_clean" in row:
                name = f"{row.get('branch_name', '')} - {row['head_name_clean']}".strip(" -")
                
            # Determine X axis
            x_val = row.get("date_ad", row.get("metric_name", row.get("branch_name", "")))
            if "date_ad" in row:
                x_label = "Date"
                
            # Determine Y axis
            # Determine Y axis — priority columns first, then fallback to any numeric column
            priority_keys = ["metric_value", "bal_current", "cagr_pct"]
            skip_keys = {
                "date_ad", "date_bs", "fiscal_year_bs", "month_name_bs",
                "head_code", "head_name_clean", "financial_category",
                "branch_name", "branch_code", "metric_name",
                "anomaly_type", "trend_direction_30d",
                "is_12m_high", "is_12m_low", "period_years",
                "date_id", "branch_id", "account_head_id",
            }
            y_val = 0
            y_found = False
            for k in priority_keys:
                if k in row and row[k] is not None:
                    try:
                        y_val = float(row[k])
                        y_found = True
                        break
                    except (ValueError, TypeError):
                        pass
            if not y_found:
                for k, v in row.items():
                    if k not in skip_keys and v is not None:
                        try:
                            y_val = float(v)
                            break
                        except (ValueError, TypeError):
                            pass
                        
            series_map[name]["x"].append(x_val)
            series_map[name]["y"].append(y_val)
            
        series_list = []
        for name, data in series_map.items():
            series_list.append({"name": name, "x": data["x"], "y": data["y"]})
            
        chart_payload = {
            "chart_type": chart_type,
            "title": title,
            "x_label": x_label,
            "y_label": y_label,
            "series": series_list
        }
        
        b64_str = GraphFactory.create_chart(chart_payload)
        
        if b64_str:
            logger.info("Graphing node generated chart deterministically")
            chart_msg = ToolMessage(
                content=f"CHART_BASE64:{b64_str}",
                name="graphing_engine",
                tool_call_id="auto_chart"
            )
            return {"messages": [chart_msg]}
            
    except Exception as e:
        logger.error(f"Graphing node failed deterministically: {e}")
        
    return {}
