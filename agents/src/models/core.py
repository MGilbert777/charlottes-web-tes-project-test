from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional
import pandas as pd
from pydantic import BaseModel, Field

# Canonical set of intent types used across classifier, orchestrator, and UI.
INTENT_TYPE = Literal["data_qa", "visualization", "analytical", "viz_refinement", "conversational"]

# Dataclass wrapper for DataFrame to keep Pydantic models serializable
# As requested: "DataFrames live in @dataclass wrappers alongside Pydantic models"
@dataclass
class DataFrameWrapper:
    df: pd.DataFrame
    name: str = "default"
    
    def to_dict(self) -> Dict[str, Any]:
        return self.df.to_dict(orient="records")
        
    def get_schema(self) -> Dict[str, str]:
        return {col: str(dtype) for col, dtype in self.df.dtypes.items()}
    
    def get_preview(self, n: int = 5) -> List[Dict[str, Any]]:
        return self.df.head(n).to_dict(orient="records")

# Pydantic models for Agent Communication

class SQLGenerationRequest(BaseModel):
    prompt: str = Field(..., description="The natural language request from the user")
    conversation_history: List[Dict[str, str]] = Field(default_factory=list, description="Previous conversation turns")

class SQLGenerationResponse(BaseModel):
    sql: str = Field(..., description="The generated BigQuery SQL query")
    explanation: Optional[str] = Field(None, description="Explanation of the query or what it does")
    is_valid: bool = Field(False, description="Whether the query passed validation (dry run or regex)")

class VizGenerationRequest(BaseModel):
    prompt: str = Field(..., description="The visualization request or refinement")
    df_schema: Dict[str, str] = Field(..., description="Schema of the dataframe (column names and types)")
    df_preview: List[Dict[str, Any]] = Field(..., description="A small preview of the data (first few rows)")

class VizGenerationResponse(BaseModel):
    chart_spec: Dict[str, Any] = Field(..., description="The Plotly or Altair chart specification as a dictionary")
    chart_type: str = Field(..., description="Type of chart generated (e.g., bar, line, scatter)")
    library: str = Field(..., description="The visualization library used (plotly or altair)")
    explanation: Optional[str] = Field(None, description="Explanation of the chart choice and design")

class IntentClassification(BaseModel):
    """Lightweight intent classification for routing user queries."""
    intent: INTENT_TYPE = Field(
        ...,
        description=(
            "One of: 'data_qa' (factual question expecting a text answer), "
            "'visualization' (create/update a chart or dashboard), "
            "'analytical' (question that benefits from both a text insight and a chart), "
            "'viz_refinement' (change how an existing chart looks without new data), "
            "'conversational' (greeting, meta-question, schema exploration, no data needed)"
        ),
    )
    reasoning: str = Field(
        ...,
        description="One-sentence explanation of why this intent was chosen.",
    )
    sql_hint: Optional[str] = Field(
        None,
        description=(
            "For data_qa/analytical: hint for the SQL shape (e.g. 'single aggregate value', "
            "'grouped time series', 'top-N ranking'). Helps the SQL agent optimise the query."
        ),
    )


class DashboardState(BaseModel):
    current_query: Optional[str] = None
    current_sql: Optional[str] = None
    current_chart_spec: Optional[Dict[str, Any]] = None
    current_chart_library: Optional[str] = None
    current_data: Optional[List[Dict[str, Any]]] = None
    text_answer: Optional[str] = None
    intent: Optional[INTENT_TYPE] = None
    follow_up_question: Optional[str] = None
    suggested_followups: List[str] = Field(default_factory=list, description="2-3 contextual follow-up questions")
    reasoning_steps: List[str] = Field(default_factory=list, description="Step-by-step reasoning trace for transparency")
    conversation_history: List[Dict[str, str]] = Field(default_factory=list)

