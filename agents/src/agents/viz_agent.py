from pydantic_ai import Agent, RunContext
from src.models.core import VizGenerationResponse
from src.config import settings, model
import json
import os

viz_agent = Agent(
    model,
    output_type=VizGenerationResponse,
    system_prompt=(
        "You are a data visualization expert.\n"
        "Your job is to generate a Vega-Lite chart specification based on the data provided.\n"
        "You must follow these rules:\n"
        "1. ALWAYS use Vega-Lite (altair). Set library to 'altair'.\n"
        "2. NEVER put actual data in the chart_spec. Set `data` to `{\"values\": []}` or omit it entirely — the app will inject the real data at render time.\n"
        "3. Use column names from the provided data profile in the encoding fields.\n"
        "4. Include a `$schema` field set to 'https://vega.github.io/schema/vega-lite/v5.json'.\n"
        "5. Choose the best mark type (bar, line, arc, point, etc.) based on the request and data.\n"
        "6. Include a descriptive title.\n"
        "7. Use the `lookup_viz_skill` tool to get premium examples and theme details for the chart type you want to generate.\n"
        "8. If you are unsure about your chart spec structure, use the `validate_chart_spec` tool to check it. "
        "If validation fails, fix the errors. Do not loop more than once."
    )
)

@viz_agent.tool
def validate_chart_spec(ctx: RunContext[None], spec_json: str) -> str:
    """Validate a Vega-Lite chart spec using the altair library.
    Pass the spec as a JSON string. Returns 'valid' or a specific error message.
    Use this to catch structural issues before finalizing your response.
    """
    try:
        import altair as alt
        spec = json.loads(spec_json) if isinstance(spec_json, str) else spec_json
        alt.Chart.from_dict(spec)
        return "valid"
    except json.JSONDecodeError as e:
        return f"Invalid JSON: {e}"
    except Exception as e:
        error_msg = str(e)
        # Trim verbose altair errors to the useful part
        if len(error_msg) > 500:
            error_msg = error_msg[:500] + "..."
        return f"SchemaValidationError: {error_msg}"


@viz_agent.tool
def lookup_viz_skill(ctx: RunContext[None], skill_name: str) -> str:
    """Lookup premium examples and theme details for a specific visualization skill (e.g., 'bar_chart', 'line_chart').
    Use this to get the exact structure and style expected for a premium chart.
    """
    current_dir = os.path.dirname(os.path.abspath(__file__))
    file_path = os.path.join(current_dir, "..", "viz_skills.json")
    
    try:
        with open(file_path, 'r') as f:
            context = json.load(f)
            
        skills = context.get("skills", {})
        themes = context.get("themes", {})
        
        result = {}
        if skill_name in skills:
            result["skill"] = skills[skill_name]
            result["theme"] = themes.get("premium", {}) # Always provide premium theme
            return json.dumps(result, indent=2)
        else:
            return f"No skill found for: {skill_name}. Available skills: {list(skills.keys())}"
    except FileNotFoundError:
        return "Viz skills file not found."
    except Exception as e:
        return f"Error reading viz skills: {e}"

