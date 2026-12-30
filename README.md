# FreeCAD Addon Analyzer

Static quality analysis tool for all registered [FreeCAD](https://www.freecad.org/) addons. It clones every addon from the official catalog, runs a battery of checks, and produces a ranked HTML report.

## Reports

A fresh report is generated daily.

- Addons Quality Report: https://freecad.github.io/Addon-Reports/
- FreeCAD Python API usage report: https://freecad.github.io/Addon-Reports/api-usage.html
- Global ecosystem health report: https://freecad.github.io/Addon-Reports/health-report.html

## What gets checked

| Check | Description |
|---|---|
| **Bandit** | Python security-oriented static analysis |
| **Dependencies** | Python package requirements extracted with pipreqs |
| **package.xml** | Validates presence and content of the addon metadata file |
| **Layout** | Verifies required files (`README`, `LICENSE`, `package.xml`) and init-module conventions |
| **GitHub stats** | Stars, forks, subscribers, open issues |
| **Matomo stats** | Download counts from the FreeCAD Addon Manager |

## Scoring

Every addon starts at **100 points** and loses points for each issue found:

| Severity | Penalty |
|---|---|
| HIGH | **−3** per issue |
| MEDIUM | **−1** per issue |
| LOW | **−0.1** per issue |

The final score is clamped to a minimum of **0**. Addons are ranked by score (descending), then by downloads.

## Running locally

**Requirements:** Python ≥ 3.11, [uv](https://github.com/astral-sh/uv), and git.

```bash
# Full run — clones all addons and generates the report
uv run analyze

# Skip cloning, reuse already cloned repos
uv run analyze --skip-clone

# Analyze only the first N addons (useful for debugging)
uv run analyze --max 10

# Analyze a single repository (cloned to a temp dir, deleted afterwards)
uv run analyze --repo https://github.com/user/MyAddon

# ...on a specific branch or tag (default: the repo's default branch)
uv run analyze --repo https://github.com/user/MyAddon --branch develop
```

The report is written to the `output/` directory as a standalone HTML file (styled with [Tabler](https://tabler.io/) via CDN) plus a JSON file: `report-<date>.*` for a full run, `report-<addon>-<date>.*` for `--repo`.

A full run also writes `api-usage.html`: which parts of the FreeCAD Python API the addons use, grouped by layer, with calls, references, number of addons and their downloads for each one. It also flags deprecated and unknown APIs, lists the unused ones, and shows the change against the snapshot of 30 days ago (`api-usage-<date>.json`).

The known and deprecated APIs come from `api_index.json` and `api_deprecated.json`. Rebuild both for a new FreeCAD version from its `.pyi` stubs and source tree: `uv run python -m freecad.addons.static_analyzer.api_index STUBS_DIR FREECAD_SOURCE_DIR`.

Addons are shown with the `<name>` declared in their `package.xml`, or the catalog name if it is missing.

With `--repo`, if the URL is registered in the catalog, the addon's catalog name is used for the file name and download stats are included (main branch only). Any repository works, so addon authors can check their addon before submitting it.

## Contributing

- PRs that follow **PEP 8** and maintain good code quality are welcome.
- AI-generated slop is generally not accepted.
