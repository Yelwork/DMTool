#!/usr/bin/env python3
"""
從 words.hk wordslist（GitHub wordshk/zilib 鏡像）匯入核心詞庫。

完整 all.csv.gz（含詞性／釋義）需自行從 https://words.hk/static/all.csv.gz 下載；
本環境無法直連 words.hk。wordslist 只有詞頭＋拼音，故用 jieba 詞頻輔助篩選常用詞。
"""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "hidden-words"
CJK = re.compile(r"^[\u4e00-\u9fff]{2,4}$")


def load_jieba_freq(path: Path) -> dict[str, int]:
    freq: dict[str, int] = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            parts = line.strip().split()
            if len(parts) < 2:
                continue
            w, fr = parts[0], parts[1]
            if not fr.isdigit():
                continue
            freq[w] = int(fr)
    return freq


def load_wordslist(path: Path) -> list[str]:
    words = []
    with path.open(encoding="utf-8") as f:
        next(f, None)  # Source line
        for line in f:
            w = line.split(",", 1)[0].strip()
            if CJK.fullmatch(w):
                words.append(w)
    return words


def load_seed(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--wordslist",
        default=str(DATA / "raw" / "wordslist.csv"),
    )
    ap.add_argument(
        "--jieba-dict",
        default="/tmp/jieba/extra_dict/dict.txt.small",
        help="jieba dict（word freq flag）",
    )
    ap.add_argument("--min-freq", type=int, default=80)
    ap.add_argument("--max-words", type=int, default=10000)
    args = ap.parse_args()

    seed_path = DATA / "seed_words.csv"
    seed = load_seed(seed_path)
    seed_words = {r["canonical_word"].strip() for r in seed}

    wordslist = load_wordslist(Path(args.wordslist))
    print(f"wordslist 2–4 字：{len(wordslist)}")

    jieba_path = Path(args.jieba_dict)
    if not jieba_path.exists():
        # fallback big
        alt = Path("/tmp/jieba/extra_dict/dict.txt.big")
        jieba_path = alt if alt.exists() else jieba_path
    freq = load_jieba_freq(jieba_path) if jieba_path.exists() else {}
    print(f"jieba freq 條目：{len(freq)}（{jieba_path}）")

    scored = []
    for w in wordslist:
        if w in seed_words:
            continue
        fr = freq.get(w, 0)
        if fr >= args.min_freq:
            scored.append((fr, w))
    scored.sort(key=lambda x: -x[0])

    picked = [w for _, w in scored[: max(0, args.max_words - len(seed_words))]]
    print(f"新收錄（freq≥{args.min_freq}）：{len(picked)}")

    # rebuild seed_words: keep existing seed first, append new
    out_rows = []
    for r in seed:
        out_rows.append(
            {
                "word_id": r["word_id"],
                "canonical_word": r["canonical_word"].strip(),
                "pos": r.get("pos") or "名詞",
                "definition": r.get("definition") or "",
                "is_target_candidate": r.get("is_target_candidate") or "FALSE",
            }
        )
    next_id = max(int(r["word_id"]) for r in out_rows) + 1
    for w in picked:
        # 常用詞預設可作謎底候選（書面）；無釋義時用佔位
        out_rows.append(
            {
                "word_id": str(next_id),
                "canonical_word": w,
                "pos": "名詞",
                "definition": f"常用詞彙：{w}",
                "is_target_candidate": "TRUE" if 2 <= len(w) <= 3 else "FALSE",
            }
        )
        next_id += 1

    out_path = DATA / "seed_words.csv"
    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "word_id",
                "canonical_word",
                "pos",
                "definition",
                "is_target_candidate",
            ],
        )
        w.writeheader()
        w.writerows(out_rows)

    # also write db_words snapshot
    db_path = DATA / "db_words.csv"
    with db_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "word_id",
                "canonical_word",
                "pos",
                "definition",
                "is_target_candidate",
            ],
        )
        w.writeheader()
        w.writerows(out_rows)

    meta = DATA / "raw" / "SOURCES.md"
    meta.write_text(
        """# 詞庫來源

## 已下載（經 GitHub 鏡像）
- `wordslist.csv`：來自 [wordshk/zilib](https://github.com/wordshk/zilib) `lists/wordslist.csv`
  - 上游：https://words.hk/faiman/analysis/wordslist/
  - 約 5 萬詞頭＋拼音；**無詞性／釋義**
- 篩選：與 jieba 常用詞頻交集（預設 freq≥80），並保留本 repo 種子詞

## 未能自動下載
- 完整粵典 `https://words.hk/static/all.csv.gz`（本 Cloud Agent 網絡不允許連 words.hk）
- 請你本機下載後放到 `data/hidden-words/raw/all.csv`，再跑：
  `python3 scripts/hidden-words/clean_wordshk.py -i data/hidden-words/raw/all.csv`

請標註來源：words.hk（Non-Commercial Open Data / wordslist 為 public domain 快照）。
""",
        encoding="utf-8",
    )

    print(f"總詞數：{len(out_rows)} → {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
