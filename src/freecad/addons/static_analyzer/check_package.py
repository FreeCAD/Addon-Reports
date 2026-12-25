# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Frank David Martínez Muñoz <mnesarco>
# SPDX-FileNotice: Part of FreeCAD.

"""
Static analysis of package.xml data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from lxml import etree  # type: ignore

from .models import Analysis, Issue

SCHEMA = "https://wiki.freecad.org/Package_Metadata"


@dataclass
class Meta:
    branch: str = ""
    version: str = ""
    license: str = ""
    description: str = ""


def _xpath(doc, query: str, namespaces: dict[str, str] | None = None):
    if not namespaces:
        return doc.xpath(query)
    for prefix, ns in namespaces.items():
        result = doc.xpath(query.replace("%:", f"{prefix}:"), namespaces=namespaces)
        if result:
            return result
    return doc.xpath(query.replace("%:", ""), namespaces=namespaces)


def _get_name(package) -> str:
    names = _xpath(package, "/%:package/%:name", namespaces={"fcp": SCHEMA})
    return (names[0].text or "").strip() if names else ""


def _check_repository(
    package,
    name: str,
    issues: list[Issue],
    repo: Path,
) -> str:
    namespaces = {"fcp": SCHEMA}
    repository = _xpath(
        package, "/%:package/%:url[@type='repository']", namespaces=namespaces
    )
    if not repository:
        issues.append(
            Issue(
                name,
                0,
                """Missing repository information (<url type="repository">...</url>)""",
            )
        )
        return ""
    else:
        branch = ""
        for url in repository:
            branch = url.get("branch")
            if not url.get("branch"):
                issues.append(
                    Issue(
                        name,
                        0,
                        """Missing repository branch information (<url type="repository" branch="...">...</url>)""",
                    )
                )
        return branch or ""


def _check_license(package, name: str, issues: list[Issue], repo: Path) -> str:
    namespaces = {"fcp": SCHEMA}
    licenses = _xpath(package, "/%:package/%:license", namespaces=namespaces)
    content = []
    for lic in licenses:
        content.append(lic.text)
        file = str(lic.get("file"))
        if not (repo / file).exists():
            issues.append(
                Issue(
                    name,
                    lic.sourceline,
                    f"""Missing license file '{file}'""",
                )
            )
    return ", ".join(content)


def _check_icon(package, name: str, issues: list[Issue], repo: Path) -> None:
    namespaces = {"fcp": SCHEMA}
    icons = _xpath(package, "/%:package//%:icon", namespaces=namespaces)
    max_icon_size_kb = 16
    max_icon_size = 1024 * max_icon_size_kb

    if not icons:
        issues.append(
            Issue(
                name,
                0,
                """Missing icon declaration""",
            )
        )
        return

    icon = icons[0]
    file: Path = repo / icon.text
    if not file.exists():
        issues.append(
            Issue(
                name,
                icon.sourceline,
                f"""Missing icon file '{icon.text}'""",
            )
        )
    else:
        if file.stat().st_size > max_icon_size:
            issues.append(
                Issue(
                    name,
                    icon.sourceline,
                    f"""Icon file '{icon.text}' is too big (>{max_icon_size_kb}kB)""",
                )
            )
        if file.suffix.lower() not in (".svg", ".svgz"):
            issues.append(
                Issue(
                    name,
                    icon.sourceline,
                    f"""Icon file '{icon.text}' is not scalable (svg)""",
                )
            )


def _check_version(package, name: str, issues: list[Issue], repo: Path) -> str:
    namespaces = {"fcp": SCHEMA}
    version = _xpath(package, "/%:package/%:version", namespaces=namespaces)
    if not version:
        issues.append(
            Issue(
                name,
                0,
                """Missing version information in package.xml""",
            )
        )
        return ""
    return version[0].text


def _check_people(package, name: str, issues: list[Issue], repo: Path) -> list[str]:
    namespaces = {"fcp": SCHEMA}
    people = []

    authors = _xpath(package, "/%:package/%:author", namespaces=namespaces)
    if not authors:
        issues.append(
            Issue(
                name,
                0,
                """Missing author information in package.xml""",
            )
        )
    else:
        people = [e.text for e in authors]

    maintainers = _xpath(package, "/%:package/%:maintainer", namespaces=namespaces)
    if not maintainers:
        issues.append(
            Issue(
                name,
                0,
                """Missing maintainers information in package.xml""",
            )
        )
    else:
        people.extend([e.text for e in maintainers])

    return list(set(map(str.strip, people)))


def _check_description(
    package,
    name: str,
    issues: list[Issue],
    repo: Path,
) -> str:
    namespaces = {"fcp": SCHEMA}
    descr = _xpath(package, "/%:package/%:description", namespaces=namespaces)
    if not descr:
        issues.append(
            Issue(
                name,
                0,
                """Missing description information in package.xml""",
            )
        )
        return ""
    return descr[0].text


def _schema_errors(package, error_log) -> list[tuple[int, str]]:
    """
    Reword libxml2 errors and report each one only where it happens: libxml2
    repeats every error on all the ancestors of the failing element.
    """
    found: dict[tuple[int, str], None] = {}  # ordered, without duplicates
    covered = set()  # reported elements and their ancestors
    echoes = []
    extra = ""

    def report(node, line: int, message: str) -> None:
        found[line, message] = None
        covered.update((node, *node.iterancestors()))

    for e in error_log:
        kind = e.type_name.removeprefix("RELAXNG_ERR_")
        if kind == "INTEREXTRA":
            # Has no location, the next error is in the extra element or its parent
            extra = e.message.split()[2]
            continue
        nodes = package.getroottree().xpath(e.path) if e.path else []
        node = nodes[0] if nodes else package
        tag = etree.QName(node).localname
        if extra:
            parent = node.getparent() if tag == extra else node
            same = list(parent.iterchildren(f"{{*}}{extra}")) or [parent]
            echoes.append((same, f"Invalid or repeated <{extra}>"))
            extra = ""
        missing = re.match(r"Expecting an element (\S+), got nothing", e.message)
        if kind == "DATATYPE":
            value = (node.text or "").strip()
            report(node, e.line, f"Invalid value '{value}' in <{tag}>")
        elif kind == "ATTRVALID":
            attrs = "".join(f' {k}="{v}"' for k, v in node.attrib.items())
            report(node, e.line, f"Missing or invalid attributes in <{tag}{attrs}>")
        elif kind == "ELEMNONS":
            report(node, e.line, f'Missing xmlns="{SCHEMA}" in <{tag}>')
        elif missing and node.find(f"{{*}}{missing[1]}") is None:
            report(node, e.line, f"Missing <{missing[1]}> directly inside <{tag}>")
        elif kind == "EXTRACONTENT" and e.message.split()[1] != tag:
            echoes.append(([node.getparent()], e.message))  # located at the child
        elif missing or kind in ("INTERSEQ", "CONTENTVALID", "EXTRACONTENT"):
            echoes.append(([node], e.message))
        else:
            report(node, e.line, e.message)

    # Keep an echo only if nothing was reported at or below its elements
    for nodes, message in echoes:
        if covered.isdisjoint(nodes):
            report(nodes[-1], nodes[-1].sourceline, message)
    return list(found)


def _check_schema(package, name: str, issues: list[Issue], repo: Path) -> None:
    schema_xml = Path(__file__).parent / "package-schema.rng.xml"
    schema = etree.RelaxNG(etree.XML(schema_xml.read_bytes()))
    if not schema.validate(package):
        for line, message in _schema_errors(package, schema.error_log):
            issues.append(Issue(name, line, message))


def check_package(analysis: Analysis, repo: Path) -> Meta:
    package_xml = repo / "package.xml"
    if not package_xml.exists():
        return Meta()

    issues = analysis.issues["HIGH"]
    package = etree.XML(package_xml.read_bytes())
    analysis.pkg_name = _get_name(package)  # first: checks below may raise

    _check_schema(
        package,
        package_xml.name,
        issues,
        repo,
    )

    branch = _check_repository(
        package,
        package_xml.name,
        issues,
        repo,
    )

    license = _check_license(
        package,
        package_xml.name,
        issues,
        repo,
    )

    version = _check_version(
        package,
        package_xml.name,
        issues,
        repo,
    )

    description = _check_description(
        package,
        package_xml.name,
        issues,
        repo,
    )

    people = _check_people(
        package,
        package_xml.name,
        analysis.issues["INFO"],
        repo,
    )

    _check_icon(
        package,
        package_xml.name,
        analysis.issues["LOW"],
        repo,
    )

    analysis.pkg_branch = branch
    analysis.pkg_license = license
    analysis.pkg_version = version
    analysis.pkg_description = description
    analysis.pkg_people = people

    if analysis.git_ref != analysis.pkg_branch:
        issues.append(
            Issue(
                package_xml.name,
                0,
                f"Declared branch '{analysis.pkg_branch}' does not match git branch '{analysis.git_ref}'",
            )
        )

    return Meta(
        branch=branch, license=license, version=version, description=description
    )
