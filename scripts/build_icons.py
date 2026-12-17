"""Build src/keystone/app/static/vendor/icons.svg (run: python scripts/build_icons.py <output>): a sprite of the Lucide icons the app uses (lucide-static 1.82.0, ISC)."""
import re
import sys
import urllib.request
from pathlib import Path

VERSION = "1.82.0"
ICONS = ["layout-dashboard", "network", "list-checks", "shield-check", "git-branch", "message-circle",
         "send", "history", "languages", "plus", "search", "pencil", "save", "badge-check", "archive",
         "circle-x", "lightbulb", "activity", "folder-tree", "book-open", "table", "sigma", "link",
         "maximize", "crosshair", "refresh-cw", "download", "triangle-alert", "user", "chevron-right",
         "x", "check", "eye", "folder", "database", "sparkles", "circle-help", "target", "plug", "upload",
         "circle-check", "folder-git-2", "file-spreadsheet", "file-code", "file-json", "play", "trash-2", "rocket"]

out = ['<svg xmlns="http://www.w3.org/2000/svg" style="display:none">',
       f"<!-- Lucide icons {VERSION} (ISC, see LICENSE.lucide), https://github.com/lucide-icons/lucide -->"]
missing = []
for name in ICONS:
    url = f"https://cdn.jsdelivr.net/npm/lucide-static@{VERSION}/icons/{name}.svg"
    try:
        svg = urllib.request.urlopen(url, timeout=30).read().decode("utf-8")
    except Exception:
        missing.append(name)
        continue
    body = re.search(r"<svg[^>]*>(.*)</svg>", svg, re.S).group(1)
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()
    out.append(f'<symbol id="i-{name}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
               f'stroke-linecap="round" stroke-linejoin="round">{body}</symbol>')
out.append("</svg>")
Path(sys.argv[1]).write_text("\n".join(out) + "\n", encoding="utf-8")
print("icons:", len(ICONS) - len(missing), "missing:", missing)
