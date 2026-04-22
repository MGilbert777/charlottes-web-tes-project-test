"""Convert Vega-Lite chart specs to Superset chart configurations.

Maps Vega-Lite encoding channels and mark types to Superset's
generate_chart config format (XYChartConfig, PieChartConfig, TableChartConfig).
"""

import json
import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Vega-Lite mark → Superset XY kind mapping
_MARK_TO_KIND = {
    "bar": "bar",
    "line": "line",
    "area": "area",
    "point": "scatter",
    "circle": "scatter",
    "square": "scatter",
    "rect": "bar",
    "tick": "bar",
}


def _parse_spec(spec: Any) -> dict:
    """Ensure spec is a dict."""
    if isinstance(spec, str):
        return json.loads(spec)
    return dict(spec)


def _extract_field(encoding: dict, channel: str) -> Optional[str]:
    """Extract field name from an encoding channel."""
    ch = encoding.get(channel, {})
    if isinstance(ch, dict):
        return ch.get("field")
    return None


def _extract_aggregate(encoding: dict, channel: str) -> Optional[str]:
    """Extract aggregate function from encoding channel."""
    ch = encoding.get(channel, {})
    if isinstance(ch, dict):
        return ch.get("aggregate")
    return None


def _extract_type(encoding: dict, channel: str) -> Optional[str]:
    """Extract data type from encoding channel."""
    ch = encoding.get(channel, {})
    if isinstance(ch, dict):
        return ch.get("type")
    return None


def _is_temporal(encoding: dict, channel: str) -> bool:
    """Check if an encoding channel is temporal."""
    return _extract_type(encoding, channel) in ("temporal", "T")


def _build_metric(field: str, aggregate: Optional[str] = None) -> dict:
    """Build a Superset metric dict."""
    if aggregate:
        agg = aggregate.upper()
        # Vega uses "mean", Superset uses "AVG"
        if agg == "MEAN":
            agg = "AVG"
        return {"name": field, "aggregate": agg, "label": f"{agg}({field})"}
    # Default: assume the column is already aggregated in the SQL
    return {"name": field, "aggregate": "SUM", "label": field}


def vega_to_superset_config(
    vega_spec: Any,
    chart_name: Optional[str] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Convert a Vega-Lite spec to a Superset chart config.

    Returns:
        Tuple of (chart_type, config_dict) suitable for generate_chart's config param.
        chart_type is one of: "xy", "pie", "table"
    """
    spec = _parse_spec(vega_spec)

    # Handle layered specs — use first layer
    if "layer" in spec and spec["layer"]:
        layer = spec["layer"][0]
        mark = layer.get("mark", spec.get("mark", "bar"))
        encoding = {**spec.get("encoding", {}), **layer.get("encoding", {})}
    else:
        mark = spec.get("mark", "bar")
        encoding = spec.get("encoding", {})

    # Normalize mark
    if isinstance(mark, dict):
        mark_type = mark.get("type", "bar")
    else:
        mark_type = str(mark)

    # Detect pie/donut
    if mark_type in ("arc",):
        return _build_pie_config(encoding, chart_name)

    # Detect table (no mark or explicit table)
    if mark_type in ("text",) and not _extract_field(encoding, "x"):
        return _build_table_config(encoding, spec, chart_name)

    # Default: XY chart
    return _build_xy_config(mark_type, encoding, chart_name)


def _build_xy_config(
    mark_type: str, encoding: dict, chart_name: Optional[str]
) -> Tuple[str, Dict[str, Any]]:
    """Build Superset XY chart config from Vega-Lite encoding."""
    kind = _MARK_TO_KIND.get(mark_type, "bar")

    x_field = _extract_field(encoding, "x")
    y_field = _extract_field(encoding, "y")
    color_field = _extract_field(encoding, "color")
    y_aggregate = _extract_aggregate(encoding, "y")

    config: Dict[str, Any] = {
        "chart_type": "xy",
        "kind": kind,
    }

    if x_field:
        config["x"] = {"name": x_field}

    if y_field:
        config["y"] = [_build_metric(y_field, y_aggregate)]

    if color_field:
        config["group_by"] = {"name": color_field}

    if _is_temporal(encoding, "x"):
        config["time_grain"] = "P1D"  # Default daily; can be refined

    return "xy", config


def _build_pie_config(
    encoding: dict, chart_name: Optional[str]
) -> Tuple[str, Dict[str, Any]]:
    """Build Superset pie chart config from Vega-Lite arc encoding."""
    theta_field = _extract_field(encoding, "theta") or _extract_field(encoding, "y")
    color_field = _extract_field(encoding, "color") or _extract_field(encoding, "x")
    theta_agg = _extract_aggregate(encoding, "theta") or _extract_aggregate(encoding, "y")

    config: Dict[str, Any] = {"chart_type": "pie"}

    if color_field:
        config["dimension"] = color_field
    if theta_field:
        config["metric"] = _build_metric(theta_field, theta_agg)

    return "pie", config


def _build_table_config(
    encoding: dict, spec: dict, chart_name: Optional[str]
) -> Tuple[str, Dict[str, Any]]:
    """Build Superset table config."""
    columns = []
    for ch in ("x", "y", "text", "color", "detail"):
        field = _extract_field(encoding, ch)
        if field and field not in columns:
            columns.append(field)

    config: Dict[str, Any] = {"chart_type": "table"}
    if columns:
        config["columns"] = [{"name": c, "label": c} for c in columns]

    return "table", config


def build_export_request(
    vega_spec: Any,
    dataset_id: int,
    chart_name: str = "",
    save: bool = True,
) -> Dict[str, Any]:
    """Build a complete generate_chart request from a Vega-Lite spec.

    Returns dict suitable for passing to SupersetClient.call_tool("generate_chart", ...).
    """
    _, config = vega_to_superset_config(vega_spec, chart_name)

    request: Dict[str, Any] = {
        "dataset_id": dataset_id,
        "config": config,
        "save_chart": save,
    }
    if chart_name:
        request["chart_name"] = chart_name

    return {"request": request}
