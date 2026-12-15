"""The README on PyPI: the build makes its relative links absolute (`fancy-pypi-readme` in
`pyproject.toml`), since PyPI resolves none of them. Checked here on the README as it is, with the
same patterns, so a link written in a form they miss fails before a release does."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent
LINK = re.compile(r'\]\(([^)\s]+)[^)]*\)|(?:src|srcset|href)=["\']([^"\']+)["\']')


def links(text: str) -> list[str]:
    return [a or b for a, b in LINK.findall(text)]


def test_every_link_is_absolute_on_pypi_and_exists_here():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = project["project"]["version"]
    relative = [u for u in links(readme) if not u.startswith(("http://", "https://", "mailto:", "#"))]
    assert relative
    for path in relative:
        assert (ROOT / path.partition("#")[0]).exists(), f"README.md links to {path}, which is not here"

    page = readme
    for sub in project["tool"]["hatch"]["metadata"]["hooks"]["fancy-pypi-readme"]["substitutions"]:
        page = re.sub(sub["pattern"], sub["replacement"].replace("$HFPR_VERSION", version), page)
    assert [u for u in links(page) if not u.startswith(("http://", "https://", "mailto:", "#"))] == []
    assert f"https://raw.githubusercontent.com/zach-blumenfeld/aip/v{version}/img/aip-logo.png" in page
    assert f"https://github.com/zach-blumenfeld/aip/blob/v{version}/docs/running.md" in page
