# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Frank David Martínez Muñoz <mnesarco>
# SPDX-FileNotice: Part of FreeCAD.

"""
Fetch and get all stats from addons.freecad.org and github.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import httpx

from .config import Config
from .models import Analysis
from .utils import thread_safe_cache


def _get_data(url: str, **params) -> Any:
    with httpx.Client() as client:
        response = client.get(url, params=params, timeout=15.0)
        response.raise_for_status()
        return response.json()


@thread_safe_cache
def _get_download_stats() -> dict[str, dict[str, int]]:
    try:
        return _get_data(Config.download_stats_endpoint)["addons"]
    except Exception:
        return {}


@thread_safe_cache
def _get_main_branches() -> dict[str, str]:
    """Map addon name -> branch_display_name of its main catalog entry."""
    cat = Path(Config.base_dir) / "catalog" / Config.catalog_path
    data = json.loads(cat.read_text())
    main = {}
    for name, versions in data.items():
        if isinstance(versions, list) and versions:
            # Main = first entry without freecad_max (legacy entries set it)
            entry = next((v for v in versions if not v.get("freecad_max")), versions[0])
            main[name] = entry.get("branch_display_name", entry.get("git_ref", ""))
    return main


@thread_safe_cache
def _get_github_stats() -> dict[str, dict[str, int]]:
    return cast(
        dict[str, dict[str, int]], _get_data(Config.github_stats_endpoint)
    )


def check_stats(analysis: Analysis, repo: Path) -> None:
    # Download stats are per addon, not per branch: only the main branch gets them.
    if _get_main_branches().get(analysis.name) == analysis.git_branch_display:
        analysis.is_main = True
        downloads = _get_download_stats().get(analysis.name.lower(), {})
        analysis.stats.downloads_total = downloads.get("all_time", 0)
        analysis.stats.downloads_30d = downloads.get("last_30_days", 0)

    github_data = _get_github_stats()
    github = github_data.get(analysis.git_repo)
    if not github:
        if analysis.git_repo.endswith(".git"):
            repo_url = analysis.git_repo[0:-4]
            github = github_data.get(repo_url)
        else:
            repo_url = f"{analysis.git_repo}.git"
            github = github_data.get(repo_url)

    if github:
        analysis.stats.direct_forks = github.get("forks_count", 0)
        analysis.stats.total_forks = github.get("network_count", 0)
        analysis.stats.stargazers = github.get("stargazers_count", 0)
        analysis.stats.open_issues = github.get("open_issues_count", 0)
        analysis.stats.subscribers = github.get("subscribers_count", 0)
        analysis.stats.created_at = github.get("created_at", "")
