#!/usr/bin/env python3
"""
Demo the 4-layer hybrid scoring anchors (no browser embedding).

Uses hybrid_index.json + culture_links.json + seed_words to show:
  cross-ref / culture / jyutping / definition max-pool / sigmoid calibration.

  python3 scripts/hidden-words/demo_hybrid_score.py --target 軌道
  python3 scripts/hidden-words/demo_hybrid_score.py --target 雪櫃 --hints 冰箱 凍飲 可樂 冷氣
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "hidden-words"


def norm(s: str) -> str:
    return re.sub(r"\s+", "", (s or "").strip().lower())


def calibrate(cos: float, bonus: float = 0.0) -> int:
    raw = min(1.0, max(0.0, cos + bonus))
    k, center = 12.0, 0.46
    sigmoid = 1 / (1 + math.exp(-k * (raw - center)))
    return min(98, max(1, round(sigmoid * 98)))


def feature_grams(text: str) -> set[str]:
    t = norm(text)
    out: set[str] = set()
    for i, ch in enumerate(t):
        if "\u4e00" <= ch <= "\u9fff":
            out.add(ch)
        if i + 1 < len(t):
            out.add(t[i : i + 2])
    return out


def set_cos(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / math.sqrt(len(a) * len(b))


def map_def(c: float) -> int:
    if c >= 0.42:
        return min(100, round(95 + ((c - 0.42) / 0.58) * 5))
    if c >= 0.28:
        return round(80 + ((c - 0.28) / 0.14) * 15)
    if c >= 0.18:
        return round(55 + ((c - 0.18) / 0.1) * 25)
    if c >= 0.1:
        return round(30 + ((c - 0.1) / 0.08) * 25)
    return round(max(0, c * 200))


def sense_pair(ha: str, sa: dict, hb: str, sb: dict) -> int:
    da, db = sa.get("yue") or "", sb.get("yue") or ""
    best = 0
    if norm(ha) and norm(ha) in norm(db):
        best = max(best, 93)
    if norm(hb) and norm(hb) in norm(da):
        best = max(best, 58)
    best = max(
        best,
        map_def(
            max(
                set_cos(feature_grams(ha), feature_grams(db)) if db else 0,
                set_cos(feature_grams(hb), feature_grams(da)) if da else 0,
            )
        ),
    )
    best = max(
        best,
        map_def(
            set_cos(
                feature_grams(ha + da + (sa.get("eng") or "")),
                feature_grams(hb + db + (sb.get("eng") or "")),
            )
        ),
    )
    return best


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True)
    ap.add_argument("--hints", nargs="*", default=None)
    ap.add_argument("--hybrid", default=str(DATA / "hybrid_index.json"))
    ap.add_argument("--culture", default=str(DATA / "culture_links.json"))
    args = ap.parse_args()

    hybrid = json.loads(Path(args.hybrid).read_text(encoding="utf-8"))
    culture = json.loads(Path(args.culture).read_text(encoding="utf-8"))
    by_pair = culture.get("by_pair") or {}
    xref = {}
    for e in hybrid.get("cross_refs") or []:
        xref[f"{e['a']}\t{e['b']}"] = int(e.get("percent") or 96)
        xref[f"{e['b']}\t{e['a']}"] = int(e.get("percent") or 96)

    target = args.target
    hints = args.hints or [
        "地鐵",
        "火車",
        "路軌",
        "鐵路",
        "巴士",
        "行星",
        "冰箱",
        "凍飲",
        "冷氣",
        "可樂",
    ]

    senses = hybrid.get("senses") or {}
    jp = hybrid.get("jyutping") or {}

    print(f"target={target}  senses={len(senses.get(target) or [])}  jp={jp.get(target)}")
    print("-" * 72)
    for h in hints:
        layers = []
        # culture
        edge = by_pair.get(f"{h}\t{target}") or by_pair.get(f"{target}\t{h}")
        if edge:
            layers.append(("culture", int(round(edge.get("percent") or edge.get("score", 0) * 100))))
        # cross
        if f"{h}\t{target}" in xref:
            layers.append(("cross_ref", xref[f"{h}\t{target}"]))
        # jyutping
        pa, pb = jp.get(h), jp.get(target)
        if pa and pb and pa == pb:
            layers.append(("jyutping_exact", 92))
        elif pa and pb and re.sub(r"[1-6]", "", pa) == re.sub(r"[1-6]", "", pb):
            layers.append(("jyutping_near_bonus", "+0.15 cos"))
        # definition max-pool
        sa = senses.get(h) or [{"yue": h, "eng": ""}]
        sb = senses.get(target) or [{"yue": target, "eng": ""}]
        def_pct = max(sense_pair(h, a, target, b) for a in sa for b in sb)
        layers.append(("definition_max", def_pct))

        scored = [p for m, p in layers if isinstance(p, int)]
        best = max(scored) if scored else 0
        print(
            f"{h:8} → best≈{best:3}% | "
            + " · ".join(f"{m}={p}" for m, p in layers)
            + f" || sigmoid(0.40/0.55)={calibrate(0.40)}/{calibrate(0.55)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
