import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import tempfile
from pathlib import Path

import pandas as pd

from src.report import Plot, DataTable, Text, Markdown, Group, Select, Page, save_report


def test_text_block():
    block = Text("Hello world")
    html = block.to_html()
    assert "Hello world" in html
    assert "dp-text" in html


def test_markdown_block():
    block = Markdown("# Title")
    html = block.to_html()
    assert "marked.parse" in html
    assert "# Title" in html


def test_plot_block():
    spec = {
        "mark": "bar",
        "encoding": {
            "x": {"field": "category", "type": "nominal"},
            "y": {"field": "value", "type": "quantitative"},
        },
    }
    data = [{"category": "A", "value": 10}, {"category": "B", "value": 20}]
    block = Plot(spec=spec, data=data)
    html = block.to_html()
    assert "vegaEmbed" in html
    assert '"mark": "bar"' in html or '"mark":"bar"' in html
    assert "$schema" in html


def test_plot_injects_data():
    spec = {"mark": "point"}
    data = [{"x": 1, "y": 2}]
    block = Plot(spec=spec, data=data)
    assert block.spec["data"]["values"] == data


def test_datatable_from_list():
    data = [{"name": "Alice", "age": 30}, {"name": "Bob", "age": 25}]
    block = DataTable(data)
    html = block.to_html()
    assert "Alice" in html
    assert "Bob" in html
    assert "dp-table-search" in html
    assert "2 rows" in html


def test_datatable_from_dataframe():
    df = pd.DataFrame({"col_a": [1, 2, 3], "col_b": ["x", "y", "z"]})
    block = DataTable(df)
    html = block.to_html()
    assert "col_a" in html
    assert "col_b" in html
    assert "3 rows" in html


def test_group_layout():
    block = Group(
        Text("One"),
        Text("Two"),
        columns=2,
    )
    html = block.to_html()
    assert "grid-template-columns: repeat(2, 1fr)" in html
    assert "One" in html
    assert "Two" in html


def test_select_tabs():
    block = Select(
        Text("Tab A content", label="Tab A"),
        Text("Tab B content", label="Tab B"),
    )
    html = block.to_html()
    assert "Tab A" in html
    assert "Tab B" in html
    assert "dpSwitchTab" in html
    # First tab visible, second hidden
    assert 'style="display:block"' in html
    assert 'style="display:none"' in html


def test_page_block():
    block = Page(
        Text("Page content"),
        title="My Report",
    )
    html = block.to_html()
    assert "My Report" in html
    assert "dp-page" in html
    assert "Page content" in html


def test_save_report_creates_file():
    page = Page(
        Markdown("# Test Report"),
        Text("Some text"),
        title="Test",
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        path = save_report(page, path=Path(tmpdir) / "test.html", title="Test Report")
        assert path.exists()
        content = path.read_text()
        assert "<!DOCTYPE html>" in content
        assert "Test Report" in content
        assert "vega-lite" in content
        assert "marked.min.js" in content
        assert "dpFilterTable" in content
        assert "dpSwitchTab" in content


def test_save_report_full_dashboard():
    """End-to-end: build a report like the Streamlit export would."""
    spec = {
        "mark": "bar",
        "encoding": {
            "x": {"field": "category", "type": "nominal"},
            "y": {"field": "total", "type": "quantitative"},
        },
    }
    data = [
        {"category": "Shoes", "total": 50000},
        {"category": "Pants", "total": 30000},
        {"category": "Shirts", "total": 20000},
    ]
    page = Page(
        Markdown("**Query:** Show me total sales by category"),
        Markdown("```sql\nSELECT category, SUM(price) AS total FROM products GROUP BY 1\n```"),
        Select(
            Plot(spec=spec, data=data, label="Chart"),
            DataTable(data, label="Data"),
        ),
        title="Sales Report",
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        path = save_report(page, path=Path(tmpdir) / "sales.html")
        content = path.read_text()
        assert "Sales Report" in content
        assert "Shoes" in content
        assert "vegaEmbed" in content
        assert "dp-tab" in content


def test_interactive_plot_injects_selection_params():
    """Interactive Plot should add dpSelect param and opacity encoding."""
    spec = {"mark": "bar", "encoding": {"x": {"field": "a"}, "y": {"field": "b"}}}
    table = DataTable([{"a": 1, "b": 2}], label="Data")
    plot = Plot(spec=spec, interactive=True, linked_table_id=table.id, label="Chart")

    # Spec should have selection param
    assert any(p["name"] == "dpSelect" for p in plot.spec["params"])
    assert plot.spec["encoding"]["opacity"]["condition"]["param"] == "dpSelect"

    # HTML should wire up the signal listener
    html = plot.to_html()
    assert "dpCrossFilter" in html
    assert table.id in html


def test_non_interactive_plot_has_no_selection():
    """Default Plot should not inject selection params."""
    spec = {"mark": "bar", "encoding": {"x": {"field": "a"}}}
    plot = Plot(spec=spec)
    assert "params" not in plot.spec
    assert "dpCrossFilter" not in plot.to_html()


def test_cross_filter_js_in_renderer():
    """The rendered HTML should include the dpCrossFilter function."""
    table = DataTable([{"x": 1}], label="Data")
    plot = Plot(
        spec={"mark": "bar", "encoding": {"x": {"field": "x"}}},
        data=[{"x": 1}],
        interactive=True,
        linked_table_id=table.id,
        label="Chart",
    )
    page = Page(plot, table, title="Cross Filter Test")
    with tempfile.TemporaryDirectory() as tmpdir:
        path = save_report(page, path=Path(tmpdir) / "cf.html")
        content = path.read_text()
        assert "dpCrossFilter" in content
        assert "dpSelect" in content
