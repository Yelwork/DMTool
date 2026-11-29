#!/usr/bin/env python3
"""
用用戶提供的粵典 wordpos.csv 更新 seed_words 的詞性，並剔除不合遊戲詞性的匯入詞。

wordpos 格式（無標準表頭）：
  第 1 行授權聲明、第 2 行空、其後「詞,['名詞']」

注意：words.hk wordpos 標明 ALL RIGHTS RESERVED／需符合開放資料條款，
請勿把原始 wordpos.csv 提交進公開 repo；本腳本只寫入清洗後的 seed。
"""

from __future__ import annotations

import argparse
import ast
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "hidden-words"
ALLOWED_POS = ("名詞", "動詞", "形容詞", "副詞")
CJK = re.compile(r"^[\u4e00-\u9fff]{2,4}$")


def parse_wordpos(path: Path) -> dict[str, str]:
    """word → 首個允許詞性（優先 名>動>形>副），否則原列表第一個。"""
    out: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        # 跳過授權行 + 空行（不一定剛好兩行，容忍亂序）
        rows = list(csv.reader(f))
    for row in rows:
        if not row or len(row) < 2:
            continue
        w_raw, pos_s = row[0].strip(), (row[1] or "").strip()
        if not w_raw or w_raw.startswith("---") or "Generated" in w_raw:
            continue
        # 異體「閒 / 閑」取第一個
        w = re.split(r"\s*/\s*", w_raw)[0].strip()
        if not CJK.fullmatch(w):
            continue
        try:
            poses = ast.literal_eval(pos_s) if pos_s.startswith("[") else [pos_s]
        except (SyntaxError, ValueError):
            poses = [pos_s.strip("'\"")]
        if not isinstance(poses, list):
            poses = [str(poses)]
        poses = [str(p).strip() for p in poses if str(p).strip() and str(p).strip() != "---"]
        chosen = next((p for p in ALLOWED_POS if p in poses), poses[0] if poses else "")
        if not chosen:
            continue
        # 保留已有時不覆蓋成較差；第一次寫入即可
        if w not in out:
            out[w] = chosen
    return out


def preferred_pos(existing: str, from_map: str) -> str:
    if from_map in ALLOWED_POS:
        return from_map
    if existing in ALLOWED_POS:
        return existing
    return from_map or existing or "名詞"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--wordpos",
        default="/tmp/wordshk/wordpos.csv",
        help="解壓後的 wordpos.csv（勿提交 raw）",
    )
    ap.add_argument(
        "--drop-disallowed",
        action="store_true",
        default=True,
        help="剔除詞性不在 名/動/形/副 的非種子匯入詞（預設開）",
    )
    ap.add_argument("--keep-seed-ids-below", type=int, default=200)
    args = ap.parse_args()

    wp_path = Path(args.wordpos)
    if not wp_path.exists():
        print(f"找不到 wordpos：{wp_path}", file=sys.stderr)
        return 1

    pos_map = parse_wordpos(wp_path)
    print(f"wordpos 可用詞頭：{len(pos_map)}")

    seed_path = DATA / "seed_words.csv"
    with seed_path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    updated = 0
    kept = []
    dropped = 0
    for r in rows:
        wid = int(r["word_id"])
        w = r["canonical_word"].strip()
        mapped = pos_map.get(w, "")
        old = (r.get("pos") or "").strip()
        new_pos = preferred_pos(old, mapped)
        if mapped and new_pos != old:
            updated += 1
        r["pos"] = new_pos

        is_curated = wid < args.keep_seed_ids_below
        allowed = any(p in new_pos for p in ALLOWED_POS)
        if args.drop_disallowed and not is_curated and not allowed:
            dropped += 1
            continue
        # 匯入詞若有真實詞性且非名/動/形/副，已 drop；候選謎底仍限 2–3 字
        if (
            str(r.get("is_target_candidate", "")).upper() in {"TRUE", "1", "YES"}
            and not (2 <= len(w) <= 3)
        ):
            r["is_target_candidate"] = "FALSE"
        kept.append(r)

    # 重新編號 word_id 連續
    for i, r in enumerate(kept, start=1):
        r["word_id"] = str(i)

    fields = [
        "word_id",
        "canonical_word",
        "pos",
        "definition",
        "is_target_candidate",
    ]
    for path in (seed_path, DATA / "db_words.csv"):
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(kept)

    print(f"更新詞性：{updated}；剔除不合詞性：{dropped}；剩餘：{len(kept)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
