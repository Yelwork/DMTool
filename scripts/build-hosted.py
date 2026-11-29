#!/usr/bin/env python3
"""Build Cursor-hostable bundle without Firebase credentials or RTDB rules."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DST = ROOT / "hosted"

SKIP_DIRS = {".git", "hosted", "node_modules", ".cursor", "__pycache__", "scripts"}
SKIP_FILES = {"database.rules.json"}


def copy_tree() -> None:
    if DST.exists():
        shutil.rmtree(DST)
    DST.mkdir(parents=True)
    for root, dirs, files in os_walk():
        rel = root.relative_to(ROOT)
        if rel.parts[:3] == ("data", "hidden-words", "raw"):
            continue
        for f in files:
            if f.endswith(".mp3"):
                continue
            if f in SKIP_FILES:
                continue
            sp = root / f
            dp = DST / rel / f if str(rel) != "." else DST / f
            dp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sp, dp)


def os_walk():
    for root, dirs, files in __import__("os").walk(ROOT):
        rootp = Path(root)
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".git")]
        if rootp == DST or DST in rootp.parents:
            dirs[:] = []
            continue
        yield rootp, dirs, files


FIREBASE_CFG = re.compile(
    r"const firebaseConfig\s*=\s*\{[\s\S]*?\};",
    re.M,
)

SCRIPT_APP = re.compile(
    r'<script src="https://www\.gstatic\.com/firebasejs/[^"]+/firebase-app-compat\.js"></script>\s*',
)
SCRIPT_AUTH = re.compile(
    r'<script src="https://www\.gstatic\.com/firebasejs/[^"]+/firebase-auth-compat\.js"></script>\s*',
)
SCRIPT_DB = re.compile(
    r'<script src="https://www\.gstatic\.com/firebasejs/[^"]+/firebase-database-compat\.js"></script>\s*',
)


def scrub_html(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    # Drop Google Firebase SDKs; use local shim (no credentials)
    text = SCRIPT_APP.sub("", text)
    text = SCRIPT_AUTH.sub("", text)
    text = SCRIPT_DB.sub(
        '<script src="./js/local-rtdb.js"></script>\n',
        text,
        count=1,
    )
    if "local-rtdb.js" not in text and path.name.endswith(".html"):
        # player.html may only have app+database
        text = text.replace(
            "</head>",
            '  <script src="./js/local-rtdb.js"></script>\n</head>',
            1,
        )
    text = FIREBASE_CFG.sub(
        "const firebaseConfig = { local: true }; // Cursor host: no cloud credentials\n",
        text,
    )
    # Remove any leftover secret-looking Firebase keys
    text = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "REMOVED", text)
    text = re.sub(r"dmtool-map-default-rtdb\.firebaseio\.com", "localhost", text)
    text = re.sub(r"dmtool-map\.firebaseapp\.com", "localhost", text)
    text = re.sub(r"1:7240565044:web:[a-z0-9]+", "REMOVED", text)
    text = re.sub(r"messagingSenderId:\s*\"[0-9]+\"", 'messagingSenderId: "0"', text)
    # Soften DM claim copy for local mode status if present
    if path.name == "hw-player.html":
        text = text.replace(
            "已連線 · ",
            "本機房 · ",
        )
    path.write_text(text, encoding="utf-8")


def main() -> int:
    copy_tree()
    for html in DST.glob("*.html"):
        scrub_html(html)
    # Ensure shim present
    shim_src = ROOT / "js" / "local-rtdb.js"
    shim_dst = DST / "js" / "local-rtdb.js"
    shim_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(shim_src, shim_dst)
    # Sanity: no firebase secrets / rules
    blob = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in DST.rglob("*") if p.is_file())
    if "AIza" in blob:
        raise SystemExit("hosted still contains API key material")
    if "firebaseio.com" in blob:
        raise SystemExit("hosted still contains databaseURL host")
    if (DST / "database.rules.json").exists():
        raise SystemExit("hosted must not ship database.rules.json")
    print(f"hosted ready under {DST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
