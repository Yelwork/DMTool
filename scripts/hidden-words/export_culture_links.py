#!/usr/bin/env python3
"""seed_culture_links.csv → culture_links.json（前端稀疏查表）"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT / "data" / "hidden-words"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA))
    args = parser.parse_args()
    data_dir = Path(args.data_dir)
    src = data_dir / "seed_culture_links.csv"
    if not src.exists():
        print(f"missing {src}")
        return 1

    edges = []
    with src.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            a = (row.get("from_word") or "").strip()
            b = (row.get("to_word") or "").strip()
            if not a or not b or a == b:
                continue
            score = float(row.get("score") or 0)
            score = max(0.0, min(1.0, score))
            bi = str(row.get("bidirectional", "1")).strip() in {"1", "TRUE", "true", "yes"}
            edges.append(
                {
                    "from": a,
                    "to": b,
                    "score": score,
                    "percent": round(score * 100, 2),
                    "tag": (row.get("tag") or "cantonese_slang").strip(),
                    "bidirectional": bi,
                    "note": (row.get("note") or "").strip(),
                }
            )

    # 建雙向索引：key = "normA\tnormB" 用原文 key 亦可；前端會 NFKC
    by_pair = {}
    for e in edges:
        by_pair[f"{e['from']}\t{e['to']}"] = e
        if e["bidirectional"]:
            by_pair[f"{e['to']}\t{e['from']}"] = {
                **e,
                "from": e["to"],
                "to": e["from"],
            }

    payload = {
        "version": 1,
        "description": "稀疏港式俚語／文化聯想邊；計分 final=max(semantic, culture)",
        "edges": edges,
        "by_pair": by_pair,
    }
    out = data_dir / "culture_links.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"exported {len(edges)} edges → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
