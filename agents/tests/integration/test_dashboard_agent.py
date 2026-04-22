import sys
import os

# Ensure project root is in path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

import pytest
import asyncio
from pydantic_ai.models.google import GoogleModel
from src.config import settings
from src.agents.dashboard_agent import dashboard_agent, DashboardDeps
from src.bigquery.client import BigQueryClient
from src.models.core import DashboardState

@pytest.fixture
def bq_client():
    return BigQueryClient()

@pytest.fixture
def dashboard_deps(bq_client):
    return DashboardDeps(bq_client=bq_client)

@pytest.fixture
def ai_model():
    return GoogleModel(settings.model_name, provider=settings.model_provider)

@pytest.mark.asyncio
async def test_sales_funnel(dashboard_deps, ai_model):
    """Test that the agent can handle a sales funnel query and discover correct values."""
    prompt = "I want to see our user journey conversion. Can you show me a breakdown of events by type (like product views, add-to-carts, and purchases) so I can see the funnel?"
    
    # Run the agent
    result = await dashboard_agent.run(prompt, deps=dashboard_deps, model=ai_model)
    state: DashboardState = result.output
    
    # Assertions
    assert state.current_query is not None
    assert state.current_sql is not None
    assert "event_type" in state.current_sql.lower()
    
    # Verify data was returned
    assert state.current_data is not None
    assert len(state.current_data) > 0
    
    # Verify it found the correct values or columns (at least 'purchase' should be there)
    found = False
    for row in state.current_data:
        for k, v in row.items():
            if 'purchase' in str(k).lower() or 'purchase' in str(v).lower():
                found = True
                break
        if found:
            break
    assert found
    
    # Verify conversion rates are calculated or present if it's a full funnel
    if 'conversion_from_previous_step' in state.current_data[0]:
         assert len(state.current_data) >= 2 # Should have at least two steps for comparison

@pytest.mark.asyncio
async def test_pop_sales(dashboard_deps, ai_model):
    """Test that the agent can handle Period-over-Period sales comparison."""
    prompt = "I need to check our recent growth. Can you compare the total sales amount from the last 30 days with the 30 days before that?"
    
    # Run the agent
    result = await dashboard_agent.run(prompt, deps=dashboard_deps, model=ai_model)
    state: DashboardState = result.output
    
    # Assertions
    assert state.current_query is not None
    assert state.current_sql is not None
    
    # Verify data was returned
    assert state.current_data is not None
    assert len(state.current_data) > 0
    
    # The result might be a single row with comparison columns or multiple rows
    first_row = state.current_data[0]
    # Verify we have keys related to sales, amount, or total
    assert any('sales' in key.lower() or 'amount' in key.lower() or 'total' in key.lower() for key in first_row)
