# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Frank David Martínez Muñoz <mnesarco>
# SPDX-FileNotice: Part of FreeCAD.

"""
FreeCAD Addon Analysis Report — Tabler Dashboard Generator.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import fields, is_dataclass
from datetime import datetime, timezone
from itertools import groupby

from . import template
from .api_usage import Usage, aggregate, unused
from .models import Analysis

# Increase when the scanner counts differently: older snapshots are not comparable
API_SNAPSHOT_VERSION = 1


def serialize(data: object) -> object:
    if is_dataclass(data):
        return {f.name: serialize(getattr(data, f.name)) for f in fields(data)}
    match data:
        case str() | int() | float():
            return data
        case list() | tuple():
            return [serialize(v) for v in data]
        case dict() | defaultdict():
            return {k: serialize(v) for k, v in data.items()}
        case datetime():
            return data.isoformat()
        case _:
            return str(data)


def group_reports(reports: list[Analysis]) -> list[list[Analysis]]:
    """One list per addon: main branch first (fallback: first by label), groups ranked by main."""
    groups: dict[str, list[Analysis]] = defaultdict(list)
    for r in reports:
        groups[r.name].append(r)
    for items in groups.values():
        items.sort(key=lambda r: (not r.is_main, r.git_branch_display.lower()))
    return sorted(
        groups.values(),
        key=lambda g: (-g[0].score, -g[0].stats.downloads_30d, g[0].display_name),
    )


def report(reports: list[Analysis]) -> str:
    """Assemble the final standalone HTML page."""

    title = "FreeCAD Addons Report"
    time_str = datetime.strftime(datetime.now(timezone.utc), "%Y-%m-%d %H:%M:%S %Z")

    total = len(reports)
    avg_score = sum(r.score for r in reports) / total if total else 0
    total_base_addons = len(set(r.name for r in reports))

    data = {
        "title": title,
        "reports": reports,
        "groups": group_reports(reports),
        "time": time_str,
        "max_items_per_group": 20,
        "avg_score": avg_score,
        "total_files": sum(r.files for r in reports),
        "total_addons": total_base_addons,
        "total_high": sum(r.high for r in reports),
        "total_medium": sum(r.medium for r in reports),
        "total_dl_y": sum(r.stats.downloads_total for r in reports),
        "total_dl_m": sum(r.stats.downloads_30d for r in reports),
    }

    return template.page_html.render(data)


def api_usage_data(usages: dict[str, Usage], addons: dict[str, Analysis]) -> list[dict]:
    """API usage by layer. `addons` maps catalog names to the analysis of the main branch."""

    def reach(names: set[str]) -> int:
        return sum(addons[n].stats.downloads_30d for n in names)

    used, not_used = aggregate(usages), unused(usages)
    layers = []
    for name in used.keys() | not_used.keys():  # some layers are not used at all
        apis = used.get(name, [])
        users = {addon for a in apis for addon, _, _ in a.addons}
        layers.append(
            {
                "name": name,
                "apis": [(a, reach({addon for addon, _, _ in a.addons})) for a in apis],
                "calls": sum(a.calls for a in apis),
                "refs": sum(a.refs for a in apis),
                "addons": len(users),
                "reach": reach(users),
                "unused": not_used.get(name, []),
            }
        )
    layers.sort(key=lambda x: (-x["addons"], -x["calls"], x["name"]))
    return layers


def api_usage_json(layers: list[dict], date: str) -> str:
    """Daily snapshot, used as baseline by later reports. Values are [addons, calls, refs]."""
    data = {
        "version": API_SNAPSHOT_VERSION,
        "date": date,
        "layers": {x["name"]: [x["addons"], x["calls"], x["refs"]] for x in layers},
        "apis": {a.name: [len(a.addons), a.calls, a.refs] for x in layers for a, _ in x["apis"]},
    }
    return json.dumps(data, separators=(",", ":"))


def api_usage_report(
    layers: list[dict],
    usages: dict[str, Usage],
    addons: dict[str, Analysis],
    baseline: dict | None,
) -> str:
    apis = [a for x in layers for a, _ in x["apis"]]
    data = {
        "title": "FreeCAD API Usage Report",
        "body": "api_body.html",
        "search_label": "APIs",
        "time": datetime.strftime(datetime.now(timezone.utc), "%Y-%m-%d %H:%M:%S %Z"),
        "layers": layers,
        "names": {name: a.display_name for name, a in addons.items()},
        "baseline": baseline,
        "kind_colors": {
            "module": "purple",
            "class": "green",
            "function": "blue",
            "method": "cyan",
            "property": "orange",
            "attribute": "yellow",
            "object type": "pink",
            "command": "teal",
        },
        "total_addons": len(usages),
        "total_apis": len(apis),
        "total_calls": sum(x["calls"] for x in layers),
        "total_deprecated": sum(1 for a in apis if a.deprecated),
        "total_unknown": sum(1 for a in apis if a.unknown),
        "total_unused": sum(len(x["unused"]) for x in layers),
        "total_files": sum(u.files for u in usages.values()),
        "total_failed": sum(u.failed for u in usages.values()),
    }
    return template.page_html.render(data)


def report_json(reports: list[Analysis]) -> str:
    """Dump report data as json"""
    reports.sort(key=lambda x: x.name)
    data = {
        "date": datetime.strftime(datetime.now(timezone.utc), "%Y-%m-%d"),
        "addons": {
            name: list(items) for name, items in groupby(reports, lambda r: r.name)
        },
    }
    return json.dumps(serialize(data), indent=2)
