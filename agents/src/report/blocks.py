"""Datapane-inspired block system for building self-contained HTML reports."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union

import pandas as pd


class Block:
    """Base class for all report blocks."""

    def __init__(self, label: Optional[str] = None):
        self.label = label
        self.id = f"block-{uuid.uuid4().hex[:8]}"

    def to_html(self) -> str:
        raise NotImplementedError


class Text(Block):
    """Plain text block."""

    def __init__(self, content: str, label: Optional[str] = None):
        super().__init__(label=label)
        self.content = content

    def to_html(self) -> str:
        escaped = self.content.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return f'<div class="dp-block dp-text"><p>{escaped}</p></div>'


class Markdown(Block):
    """Markdown text block. Rendered client-side via marked.js."""

    def __init__(self, content: str, label: Optional[str] = None):
        super().__init__(label=label)
        self.content = content

    def to_html(self) -> str:
        safe_content = json.dumps(self.content)
        return (
            f'<div class="dp-block dp-markdown" id="{self.id}"></div>\n'
            f"<script>document.getElementById('{self.id}').innerHTML = "
            f"marked.parse({safe_content});</script>"
        )


class Plot(Block):
    """Embeds a Vega-Lite / Altair chart specification.

    Args:
        spec: A Vega-Lite specification dict.
        data: Optional row data injected as ``spec["data"]["values"]``.
        label: Display label used by parent Select/Group blocks.
        interactive: If True, inject a point-selection parameter so users can
            click chart elements to cross-filter linked DataTables.
        linked_table_id: The DOM id of a sibling DataTable to filter on
            selection.  Requires ``interactive=True``.
    """

    def __init__(
        self,
        spec: Dict[str, Any],
        data: Optional[List[Dict[str, Any]]] = None,
        label: Optional[str] = None,
        interactive: bool = False,
        linked_table_id: Optional[str] = None,
    ):
        super().__init__(label=label)
        self.spec = dict(spec)
        self.interactive = interactive
        self.linked_table_id = linked_table_id
        if data is not None:
            self.spec["data"] = {"values": data}
        if "$schema" not in self.spec:
            self.spec["$schema"] = "https://vega.github.io/schema/vega-lite/v5.json"

        # Inject selection params for interactive mode
        if self.interactive:
            selection_param = {
                "name": "dpSelect",
                "select": {"type": "point", "encodings": ["x"]},
            }
            if "params" not in self.spec:
                self.spec["params"] = []
            # Ensure params is a list (LLM may have returned it as a string)
            if isinstance(self.spec["params"], str):
                try:
                    self.spec["params"] = json.loads(self.spec["params"])
                except (json.JSONDecodeError, ValueError):
                    self.spec["params"] = []
            # Avoid duplicating if already present
            if not any(p.get("name") == "dpSelect" for p in self.spec["params"]):
                self.spec["params"].append(selection_param)
            # Add conditional opacity so selected items highlight
            enc = self.spec.get("encoding", {})
            if isinstance(enc, str):
                try:
                    enc = json.loads(enc)
                    self.spec["encoding"] = enc
                except (json.JSONDecodeError, ValueError):
                    enc = {}
            if "opacity" not in enc:
                self.spec.setdefault("encoding", {})["opacity"] = {
                    "condition": {"param": "dpSelect", "value": 1},
                    "value": 0.3,
                }

    def to_html(self) -> str:
        spec_json = json.dumps(self.spec)
        embed_script = (
            f"vegaEmbed('#{self.id}', {spec_json}, {{actions: true}})"
        )
        if self.interactive and self.linked_table_id:
            # After embedding, attach a signal listener that cross-filters
            embed_script = (
                f"vegaEmbed('#{self.id}', {spec_json}, {{actions: true}}).then(function(res) {{\n"
                f"  res.view.addSignalListener('dpSelect', function(name, value) {{\n"
                f"    dpCrossFilter('{self.linked_table_id}', value);\n"
                f"  }});\n"
                f"}})"
            )
        return (
            f'<div class="dp-block dp-plot" id="{self.id}"></div>\n'
            f"<script>{embed_script};</script>"
        )


class DataTable(Block):
    """Interactive HTML data table from a pandas DataFrame or list of dicts."""

    def __init__(
        self,
        data: Union[pd.DataFrame, List[Dict[str, Any]]],
        label: Optional[str] = None,
        max_rows: int = 500,
    ):
        super().__init__(label=label)
        if isinstance(data, pd.DataFrame):
            self.df = data.head(max_rows)
        else:
            self.df = pd.DataFrame(data).head(max_rows)

    def to_html(self) -> str:
        columns = list(self.df.columns)
        rows = self.df.to_dict(orient="records")

        header = "".join(f"<th>{col}</th>" for col in columns)
        body_rows = []
        for row in rows:
            cells = "".join(f"<td>{row.get(col, '')}</td>" for col in columns)
            body_rows.append(f"<tr>{cells}</tr>")
        body = "\n".join(body_rows)

        return (
            f'<div class="dp-block dp-datatable">\n'
            f'  <div class="dp-table-controls">\n'
            f'    <input type="text" class="dp-table-search" '
            f'placeholder="Search..." onkeyup="dpFilterTable(this, \'{self.id}\')">\n'
            f'    <span class="dp-table-info">{len(rows)} rows</span>\n'
            f'  </div>\n'
            f'  <div class="dp-table-wrapper">\n'
            f'    <table id="{self.id}">\n'
            f"      <thead><tr>{header}</tr></thead>\n"
            f"      <tbody>{body}</tbody>\n"
            f"    </table>\n"
            f"  </div>\n"
            f"</div>"
        )


class Group(Block):
    """Layout block that arranges children in a grid."""

    def __init__(
        self,
        *children: Block,
        columns: int = 1,
        label: Optional[str] = None,
    ):
        super().__init__(label=label)
        self.children = list(children)
        self.columns = columns

    def to_html(self) -> str:
        inner = "\n".join(
            f'<div class="dp-group-item">{child.to_html()}</div>'
            for child in self.children
        )
        return (
            f'<div class="dp-block dp-group" '
            f'style="display:grid; grid-template-columns: repeat({self.columns}, 1fr); gap: 1rem;">\n'
            f"{inner}\n</div>"
        )


class Select(Block):
    """Tabbed container — each child becomes a tab identified by its label."""

    def __init__(self, *children: Block, label: Optional[str] = None):
        super().__init__(label=label)
        self.children = list(children)

    def to_html(self) -> str:
        tabs_html = []
        panels_html = []
        for i, child in enumerate(self.children):
            tab_label = child.label or f"Tab {i + 1}"
            tab_id = f"{self.id}-tab-{i}"
            active = "active" if i == 0 else ""
            tabs_html.append(
                f'<button class="dp-tab {active}" '
                f"onclick=\"dpSwitchTab('{self.id}', {i})\">{tab_label}</button>"
            )
            display = "block" if i == 0 else "none"
            panels_html.append(
                f'<div class="dp-tab-panel" id="{tab_id}" style="display:{display}">\n'
                f"{child.to_html()}\n</div>"
            )

        return (
            f'<div class="dp-block dp-select" id="{self.id}">\n'
            f'  <div class="dp-tab-bar">{"".join(tabs_html)}</div>\n'
            f'  <div class="dp-tab-panels">{"".join(panels_html)}</div>\n'
            f"</div>"
        )


class Page(Block):
    """Top-level page container with a title."""

    def __init__(self, *children: Block, title: str = "Report"):
        super().__init__(label=title)
        self.title = title
        self.children = list(children)

    def to_html(self) -> str:
        inner = "\n".join(child.to_html() for child in self.children)
        return f'<div class="dp-page"><h1 class="dp-page-title">{self.title}</h1>\n{inner}\n</div>'
