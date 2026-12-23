"""Assemble aipgraph.org into one folder: the page, and the repository's own files it serves.

    python site/build.py            writes site/dist/
    python site/build.py --serve    the same, then serves it on http://localhost:8090

`install.sh` is copied from where it lives, so the site never has a copy of its own to fall behind.
`.github/workflows/site.yml` runs this and deploys the folder. Standard library only.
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

FILES = [
    SITE / "index.html",
    SITE / "style.css",
    SITE / "theme-teal.css",    # style.css says which theme is on
    SITE / "theme-blue.css",
    SITE / "logo.webp",
    SITE / "architecture-light.webp",    # pictures of docs/figures/aip-end-to-end.html, in the site's colors
    SITE / "architecture-dark.webp",
    SITE / "icon.png",
    SITE / "card.png",    # the preview a shared link shows; card.html is its source
    REPO / "install.sh",
    SITE / "demo.mp4",    # made from the README's GIF, see below
    SITE / "demo-poster.webp",
]
FOLDERS = ["blog", "ai-child-safety"]    # the blog's list, and each post in a folder named for its address

# The demo is the README's GIF as a video. To make both files again when the GIF changes, from the
# repository's root:
#
#   GIF=console/docs/screenshots/quickstart/build-run-audit.gif
#   ffmpeg -y -i $GIF -an -c:v libx264 -preset veryslow -tune stillimage -crf 16 -g 750 -refs 4 \
#     -vf "fps=25,scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,format=yuv420p" \
#     -colorspace bt709 -color_primaries bt709 -color_trc bt709 -movflags +faststart site/demo.mp4
#   ffmpeg -i $GIF -vf "select='gte(t,95)'" -frames:v 1 -c:v png -f image2pipe - |
#     cwebp -q 80 -m 6 -o site/demo-poster.webp -- -


def build() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
    for file in FILES:
        shutil.copyfile(file, OUT / file.name)
    for folder in FOLDERS:
        shutil.copytree(SITE / folder, OUT / folder)
    print(f"wrote {OUT} ({len(FILES)} files, {len(FOLDERS)} folders)")


if __name__ == "__main__":
    build()
    if "--serve" in sys.argv[1:]:
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=OUT)
        print("http://localhost:8090")
        http.server.ThreadingHTTPServer(("127.0.0.1", 8090), handler).serve_forever()
