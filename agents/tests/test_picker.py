import pandas as pd
from src.viz.picker import get_override_chart_type

def test_get_override_chart_type():
    df = pd.DataFrame() # Empty DF is fine for this test
    
    assert get_override_chart_type("show me a bar chart", df) == "bar"
    assert get_override_chart_type("make a line graph", df) == "line"
    assert get_override_chart_type("scatter plot", df) == "scatter"
    assert get_override_chart_type("pie chart of sales", df) == "pie"
    assert get_override_chart_type("histogram of ages", df) == "histogram"
    assert get_override_chart_type("just show data", df) is None
