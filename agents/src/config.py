from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
import os
from pydantic_ai.models.google import GoogleModel

class Settings(BaseSettings):
    # GCP Settings
    project_id: str = Field(
        default="quantum-theorem-492518-e1",
        description="GCP Project ID. Will fallback to active gcloud project if not set."
    )
    dataset_name: str = Field(
        default="gendash_dataset", 
        description="BigQuery Dataset Name"
    )
    sa_key_path: str = Field(
        default="",
        description="Path to Service Account JSON key file. Leave empty to use ADC (Workload Identity on GKE)."
    )

    # BigQuery MCP Toolbox (genai-toolbox) endpoint
    toolbox_url: str = Field(
        default="http://localhost:5000/mcp",
        description="MCP Toolbox HTTP endpoint for BigQuery tools"
    )
    
    # Model Settings
    # Using gemini-2.5-flash as default for speed and cost, can be overridden
    model_name: str = Field(
        default="gemini-2.5-flash", 
        description="Gemini model name for agents"
    )
    model_provider: str = Field(
        default="google-vertex", 
        description="Model provider (google-gla or google-vertex)"
    )
    
    # Superset MCP Settings
    superset_mcp_url: str = Field(
        default="http://localhost:5008/mcp",
        description="Superset MCP server URL (streamable-http endpoint)"
    )
    superset_rest_url: str = Field(
        default="",
        description="Superset REST API base URL (e.g. http://superset:8088). "
                    "If empty, derived from superset_mcp_url host."
    )
    superset_username: str = Field(default="admin", description="Superset admin username")
    superset_password: str = Field(default="admin", description="Superset admin password")

    # UI Settings
    app_title: str = "GenDash - AI Dashboard Generator"
    
    # Allow overriding via .env file
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

settings = Settings()

# Initialize the model based on settings
model = GoogleModel(settings.model_name, provider=settings.model_provider)

# Post-init to try to get project ID from gcloud if default is used and not found in env
if settings.project_id == "quantum-theorem-492518-e1" and not os.environ.get("PROJECT_ID"):
    try:
        import subprocess
        result = subprocess.run(
            ["gcloud", "config", "get-value", "project"], 
            capture_output=True, text=True, check=True
        )
        project = result.stdout.strip()
        if project:
            settings.project_id = project
    except Exception:
        pass
