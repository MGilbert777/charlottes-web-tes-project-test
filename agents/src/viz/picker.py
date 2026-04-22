from typing import Optional
import pandas as pd

def get_override_chart_type(prompt: str, df: pd.DataFrame) -> Optional[str]:
    """Checks if the prompt explicitly requests a chart type and returns it if so.
    This provides deterministic overrides as requested.
    """
    prompt_lower = prompt.lower()
    if "bar chart" in prompt_lower or "bar graph" in prompt_lower:
        return "bar"
    if "line chart" in prompt_lower or "line graph" in prompt_lower:
        return "line"
    if "scatter" in prompt_lower:
        return "scatter"
    if "pie" in prompt_lower:
        return "pie"
    if "histogram" in prompt_lower:
        return "histogram"
        
    return None
