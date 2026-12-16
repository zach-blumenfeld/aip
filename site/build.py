"""Assemble aipgraph.org into one folder: the page, and the repository's own files it serves.

    python site/build.py            writes site/dist/
    python site/build.py --serve    the same, then serves it on http://localhost:8090

`install.sh` and the demo are copied from where they live, so the site never has a copy of its own
to fall behind. `.github/workflows/site.yml` runs this and deploys the folder. Standard library only.
"""

from __future__ import annotations

import functools
import http.server
import shutil
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent
REPO = SITE.parent
OUT = SITE / "dist"
QUICKSTART = REPO / "console" / "docs" / "screenshots" / "quickstart"

FILES = [
    SITE / "index.html",
    SITE / "style.css",
    SITE / "theme-teal.css",    # style.css says which theme is on
    SITE / "theme-blue.css",
    SITE / "logo.webp",
    SITE / "icon.png",
    SITE / "card.png",    # the preview a shared link shows; card.html is its source
    REPO / "install.sh",
    QUICKSTART / "build-run-audit.gif",
    QUICKSTART / "billing-support.png",    # in place of the GIF for readers who ask for less motion
]


def build() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
    for file in FILES:
        shutil.copyfile(file, OUT / file.name)
    print(f"wrote {OUT} ({len(FILES)} files)")


if __name__ == "__main__":
    build()
    if "--serve" in sys.argv[1:]:
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=OUT)
        print("http://localhost:8090")
        http.server.ThreadingHTTPServer(("127.0.0.1", 8090), handler).serve_forever()
