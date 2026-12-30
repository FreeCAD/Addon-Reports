# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Frank David Martínez Muñoz <mnesarco>
# SPDX-FileNotice: Part of FreeCAD.

"""
Main process pipeline.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from threading import Thread

import httpx

from . import format as fmt
from . import gitcmd
from .api_usage import scan_repo
from .check_bandit import check_bandit
from .check_layout import check_layout
from .check_package import check_package
from .check_rules import check_rules
from .check_stats import check_stats
from .config import Config
from .extract_deps import repo_requirements
from .models import Analysis, Issue

_id_pattern = re.compile(r"[^\w.-]+")


def search_files(base: Path, name: str, *, regex: bool = False) -> list[Path]:
    if not base.is_dir():
        raise ValueError(f"{base} is not a valid directory")

    base = base.resolve()
    if not regex:
        if (path := base / name).exists():
            return [path]
        return []

    pattern = re.compile(name, re.IGNORECASE)

    return [p for p in base.rglob("*") if pattern.fullmatch(str(p.relative_to(base)))]


def check_file_present(
    analysis: Analysis,
    base: Path,
    name: str,
    severity: str = "HIGH",
    message: str = "File not found.",
    *,
    regex: bool = False,
) -> None:
    files = search_files(base, name, regex=regex)
    if not files:
        name = name.replace(r"\.", ".") if regex else name
        if level := analysis.issues.get(severity):
            level.append(Issue(name, 0, message))
        else:
            analysis.issues[severity] = [Issue(name, 0, message)]


def repo_task(repo: Path, analysis: Analysis, dep_tasks: list[Thread]) -> None:
    check_bandit(analysis, repo)
    check_stats(analysis, repo)

    deps = Thread(target=repo_requirements, args=(analysis, repo))
    dep_tasks.append(deps)
    deps.start()

    check_file_present(analysis, repo, r"package\.xml", "HIGH", regex=True)
    check_file_present(analysis, repo, r"license.*", "LOW", regex=True)
    check_file_present(analysis, repo, r"readme\.md", "HIGH", regex=True)
    check_package(analysis, repo)
    check_layout(analysis, repo)
    check_rules(analysis, repo)


def start():
    if not Config.skip_clone:
        gitcmd.clone_repos()

    target_path = Path(Config.base_dir) / Config.repositories_dir
    if not target_path.exists():
        target_path.mkdir(parents=True)

    tasks: list[Thread] = []
    dep_tasks: list[Thread] = []
    reports: list[Analysis] = []
    paths: dict[tuple[str, str], Path] = {}
    j_idx = 0

    for name, branch_display, _, _, path in gitcmd.catalog_entries():
        if path.is_dir():
            analysis = Analysis(
                name,
                git_ref=gitcmd.get_branch(path) or gitcmd.get_tag(path),
                git_branch_display=branch_display,
            )
            reports.append(analysis)
            paths[name, branch_display] = path
            thread = Thread(target=repo_task, args=(path, analysis, dep_tasks))
            j_idx += 1
            tasks.append(thread)
            thread.start()
            if Config.max_repos > 0 and j_idx >= Config.max_repos:
                break

    # Synchronize
    for t in tasks:
        if t is not None:
            t.join()

    for t in dep_tasks:
        if t is not None:
            t.join()

    write_report(reports)
    write_api_usage(reports, paths)


def write_report(reports: list[Analysis], prefix: str = "report") -> None:
    output_dir = Path(Config.base_dir) / "output"
    output_dir.mkdir(exist_ok=True)

    date = datetime.strftime(datetime.now(timezone.utc), "%Y-%m-%d")
    reports.sort(key=lambda x: (-x.score, -x.stats.downloads_30d, x.name))
    (output_dir / f"{prefix}-{date}.html").write_text(fmt.report(reports))
    (output_dir / f"{prefix}-{date}.json").write_text(fmt.report_json(reports))
    print(f"Report written to {output_dir / prefix}-{date}.html")


def api_usage_baseline(output_dir: Path, today: date) -> dict | None:
    """Snapshot of 30 days ago, or the oldest one after that. Local files first, then published."""
    online = True
    with httpx.Client(timeout=15.0) as client:
        for days in range(30, 0, -1):
            name = f"api-usage-{today - timedelta(days=days)}.json"
            data = None
            try:
                if (output_dir / name).exists():
                    data = json.loads((output_dir / name).read_text())
                elif online:
                    response = client.get(f"{Config.reports_url}/{name}")
                    data = response.json() if response.status_code == 200 else None
            except httpx.TransportError:
                online = False
            except ValueError:
                print(f"Ignoring invalid snapshot {name}")
            if data and data.get("version") == fmt.API_SNAPSHOT_VERSION:
                return data
    return None


def write_api_usage(reports: list[Analysis], paths: dict[tuple[str, str], Path]) -> None:
    """Usage of the FreeCAD API, main branch of each addon only."""
    print("Analyzing FreeCAD API usage...")
    addons = {group[0].name: group[0] for group in fmt.group_reports(reports)}
    usages = {n: scan_repo(paths[n, a.git_branch_display]) for n, a in addons.items()}
    layers = fmt.api_usage_data(usages, addons)

    output_dir = Path(Config.base_dir) / "output"
    today = datetime.now(timezone.utc).date()
    baseline = api_usage_baseline(output_dir, today)
    output = output_dir / "api-usage.html"
    output.write_text(fmt.api_usage_report(layers, usages, addons, baseline))
    if Config.max_repos <= 0:  # a partial run is not a valid baseline
        (output_dir / f"api-usage-{today}.json").write_text(fmt.api_usage_json(layers, str(today)))
    print(f"Report written to {output}")


def _norm_url(url: str) -> str:
    return url.strip().rstrip("/").removesuffix(".git").lower()


def start_single(repo_url: str, branch: str = "") -> None:
    """Analyze a single repository cloned into a temp dir, discarded afterwards."""
    gitcmd.clone_catalog()  # check_stats and extract_deps read it

    url_name = _norm_url(repo_url).rpartition("/")[2] or "addon"
    # extract_deps caches by folder name and never expires: drop it before and after
    dep_cache = Path(Config.base_dir) / ".tmp" / f"{url_name}.txt"

    with tempfile.TemporaryDirectory(prefix="fpa-") as tmp:
        path = Path(tmp) / url_name
        gitcmd.clone_repo(repo_url, str(path), branch)
        if not path.is_dir():
            sys.exit(f"Failed to clone {repo_url}")

        ref = gitcmd.get_branch(path) or gitcmd.get_tag(path)
        matches = [
            (name, display, git_ref)
            for name, display, url, git_ref, _ in gitcmd.catalog_entries()
            if _norm_url(url) == _norm_url(repo_url)
        ]
        # Prefer the catalog entry for the cloned ref, so download stats/main branch match
        name, display, _ = next(
            (m for m in matches if m[2] == ref),
            (matches[0][0], ref, ref) if matches else (url_name, ref, ref),
        )

        analysis = Analysis(name, git_ref=ref, git_branch_display=display)
        dep_tasks: list[Thread] = []
        dep_cache.unlink(missing_ok=True)
        try:
            repo_task(path, analysis, dep_tasks)
            for t in dep_tasks:
                t.join()
        finally:
            dep_cache.unlink(missing_ok=True)

    write_report([analysis], f"report-{_id_pattern.sub('-', name)}")
