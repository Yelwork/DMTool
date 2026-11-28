#!/usr/bin/env python3
"""
《粵典》Words.hk CSV → 核心詞庫 + 同義詞映射（純標準庫）

用法：
  python3 clean_wordshk.py --input words_hk_raw.csv
  python3 clean_wordshk.py --input words_hk_raw.csv --out-dir ../../data/hidden-words
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import OrderedDict
from pathlib import Path

ALLOWED_POS = {"名詞", "動詞", "形容詞", "副詞"}
EXCLUDED_LABELS = {"文言", "古語", "粗俗", "忌諱", "專有名詞", "人名"}
GENERIC_ALIASES = {"東西", "地方", "時候", "事情", "意思"}
SYNONYM_PATTERN = re.compile(
    r"(?:即係|又叫|書面語：|亦作|同「)[『「\"']?([\u4e00-\u9fff]{2,4})"
)

COLUMN_ALIASES = {
    "word": ["word", "詞", "詞頭", "headword", "entry"],
    "pos": ["pos", "詞性", "part_of_speech"],
    "label": ["label", "標籤", "tags", "tag"],
    "yue_meaning": [
        "yue_meaning",
        "粵",
        "粵解",
        "explanation_yue",
        "def_yue",
        "釋義",
    ],
    "eng_meaning": [
        "eng_meaning",
        "英",
        "英解",
        "explanation_eng",
        "def_eng",
    ],
}


def normalize_header(fieldnames: list[str]) -> dict[str, str]:
    """原始欄位名 → 標準名"""
    lower = {c.lower().strip(): c for c in fieldnames}
    mapping = {}
    for canonical, candidates in COLUMN_ALIASES.items():
        for cand in candidates:
            if cand.lower() in lower:
                mapping[lower[cand.lower()]] = canonical
                break
    return mapping


def clean_definition(text: str) -> str:
    text = str(text or "")
    text = re.split(r"eg\.|例：|例子：|\n", text)[0]
    text = re.sub(r"（.*?）|\(.*?\)", "", text)
    return text.strip(" ；;。，,")


def is_valid_game_word(word: str, pos: str, label: str) -> bool:
    word = word.strip()
    if not re.fullmatch(r"[\u4e00-\u9fff]{2,4}", word):
        return False
    if not any(p in pos for p in ALLOWED_POS):
        return False
    if any(bad in label for bad in EXCLUDED_LABELS):
        return False
    return True


def check_target_candidate(word: str, pos: str, label: str) -> bool:
    is_hk_flavor = ("香港" in label) or ("口語" in label)
    is_noun_or_verb = ("名詞" in pos) or ("動詞" in pos)
    good_length = 2 <= len(word) <= 3
    return bool(is_hk_flavor and is_noun_or_verb and good_length)


def main() -> int:
    parser = argparse.ArgumentParser(description="清洗《粵典》CSV 產出詞庫與 aliases")
    parser.add_argument("--input", "-i", required=True, help="粵典原始 CSV 路徑")
    parser.add_argument(
        "--out-dir",
        "-o",
        default=str(Path(__file__).resolve().parents[2] / "data" / "hidden-words"),
        help="輸出目錄",
    )
    parser.add_argument(
        "--keep-canonical",
        nargs="*",
        default=[],
        help="即使出現在 aliases 也保留在主表的白名單詞",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not input_path.exists():
        print(f"找不到輸入檔：{input_path}", file=sys.stderr)
        return 1

    print(f"正在讀取《粵典》原始資料：{input_path}")
    with input_path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            print("CSV 無表頭", file=sys.stderr)
            return 1
        header_map = normalize_header(list(reader.fieldnames))
        raw_rows = []
        for row in reader:
            mapped = {header_map.get(k, k): (v or "") for k, v in row.items()}
            for col in ("word", "pos", "label", "yue_meaning", "eng_meaning"):
                mapped.setdefault(col, "")
            raw_rows.append(mapped)

    print("正在過濾詞性與字數...")
    filtered = []
    for row in raw_rows:
        if not is_valid_game_word(row["word"], row["pos"], row["label"]):
            continue
        cdef = clean_definition(row["yue_meaning"])
        if len(cdef) < 2:
            cdef = clean_definition(row["eng_meaning"])
        if len(cdef) < 2:
            continue
        filtered.append(
            {
                "word": row["word"].strip(),
                "pos": row["pos"].strip(),
                "label": row["label"].strip(),
                "clean_def": cdef,
            }
        )

    # 合併同詞頭多義項（最多 2 條）
    grouped: OrderedDict[str, dict] = OrderedDict()
    for row in filtered:
        w = row["word"]
        if w not in grouped:
            grouped[w] = {
                "word": w,
                "pos": row["pos"],
                "label": row["label"],
                "defs": [],
            }
        if row["clean_def"] not in grouped[w]["defs"] and len(grouped[w]["defs"]) < 2:
            grouped[w]["defs"].append(row["clean_def"])

    aliases_rows = []
    for item in grouped.values():
        definition = "；".join(item["defs"])
        for alias in SYNONYM_PATTERN.findall(definition):
            if alias != item["word"] and alias not in GENERIC_ALIASES:
                aliases_rows.append(
                    {"alias_word": alias, "canonical_word": item["word"]}
                )

    # aliases 去重（先出現優先）
    seen_alias = set()
    unique_aliases = []
    for a in aliases_rows:
        if a["alias_word"] in seen_alias:
            continue
        seen_alias.add(a["alias_word"])
        unique_aliases.append(a)

    whitelist = set(args.keep_canonical)
    aliases_to_remove = {a["alias_word"] for a in unique_aliases} - whitelist

    canonical = []
    for item in grouped.values():
        if item["word"] in aliases_to_remove:
            continue
        canonical.append(
            {
                "canonical_word": item["word"],
                "pos": item["pos"],
                "definition": "；".join(item["defs"]),
                "is_target_candidate": check_target_candidate(
                    item["word"], item["pos"], item["label"]
                ),
            }
        )

    for i, row in enumerate(canonical, start=1):
        row["word_id"] = i

    word_to_id = {r["canonical_word"]: r["word_id"] for r in canonical}
    aliases_out = []
    for a in unique_aliases:
        wid = word_to_id.get(a["canonical_word"])
        if wid is None:
            continue
        aliases_out.append({"alias_word": a["alias_word"], "word_id": wid})

    words_path = out_dir / "db_words.csv"
    aliases_path = out_dir / "db_word_aliases.csv"
    with words_path.open("w", encoding="utf-8-sig", newline="") as f:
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
        for r in canonical:
            w.writerow(
                {
                    **r,
                    "is_target_candidate": "TRUE" if r["is_target_candidate"] else "FALSE",
                }
            )
    with aliases_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["alias_word", "word_id"])
        w.writeheader()
        w.writerows(aliases_out)

    n_candidates = sum(1 for r in canonical if r["is_target_candidate"])
    print("清洗完成！共產出：")
    print(f"1. 核心標準詞庫 ({words_path.name}): {len(canonical)} 詞")
    print(f"   - 其中適合作為每日謎底的精選詞: {n_candidates} 詞")
    print(f"2. 同義詞映射表 ({aliases_path.name}): {len(aliases_out)} 組對應")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
