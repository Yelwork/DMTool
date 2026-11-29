#!/usr/bin/env python3
"""
匯入用戶提供的粵典 all.csv（words.hk 匯出格式）→ seed_words / aliases。

格式：id, headword:jyutping, content, _, status, visibility
content 含 (pos:)(label:)(sim:) 與 yue:/eng: 釋義。

原始 all.csv 授權標頭要求符合 https://words.hk/base/hoifong/ ，
請勿把 raw 提交進公開 repo。
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "hidden-words"

ALLOWED_POS = {"名詞", "動詞", "形容詞", "副詞"}
EXCLUDED_LABELS = {"文言", "古語", "粗俗", "忌諱", "專有名詞", "人名"}
GENERIC_ALIASES = {"東西", "地方", "時候", "事情", "意思"}
CJK = re.compile(r"^[\u4e00-\u9fff]{2,4}$")
TAG_RE = re.compile(r"\(([^:\n)]+):([^)]*)\)")
YUE_RE = re.compile(r"(?m)^yue:(.+)$")
SYNONYM_PATTERN = re.compile(
    r"(?:即係|又叫|書面語：|亦作|同「)[『「\"']?([\u4e00-\u9fff]{2,4})"
)
# clean_def 去 # 後：「同埋單」
SAME_AS = re.compile(r"(?:^|；)同([\u4e00-\u9fff]{2,4})")

# 港式主詞優先：書面／大陸詞降為 alias
PREFER_CANONICAL = {
    "冰箱": "雪櫃",
    "空調": "冷氣",
    "結賬": "埋單",
    "結帳": "埋單",
}


def clean_def(text: str) -> str:
    text = str(text or "")
    text = re.sub(r"#([^\s#，。；、（）]+)", r"\1", text)
    text = re.split(r"（量詞|eg\.|例：|例子：", text)[0]
    text = re.sub(r"（.*?）|\(.*?\)", "", text)
    return text.strip(" ；;。，,")


def parse_headword(cell: str) -> str:
    head = cell.split(":", 1)[0].strip()
    if " / " in head:
        head = head.split(" / ", 1)[0].strip()
    return head


def parse_entries(path: Path) -> list[dict]:
    out = []
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.reader(f):
            if len(row) < 3 or not (row[0] or "").isdigit():
                continue
            content = row[2] or ""
            if "NO DATA" in content:
                continue
            word = parse_headword(row[1] or "")
            if not CJK.fullmatch(word):
                continue
            tags = TAG_RE.findall(content)
            poses = [v for k, v in tags if k == "pos"]
            labels = [v for k, v in tags if k == "label"]
            sims = [v.strip() for k, v in tags if k == "sim" and v.strip()]
            yues = YUE_RE.findall(content)
            if not poses or not yues:
                continue
            pos = poses[0]
            label = " ".join(labels)
            if pos not in ALLOWED_POS:
                continue
            if any(bad in label for bad in EXCLUDED_LABELS):
                continue
            cdef = clean_def(yues[0])
            if len(cdef) < 2:
                continue
            extra = clean_def(yues[1]) if len(yues) > 1 else ""
            if extra and extra != cdef:
                cdef = f"{cdef}；{extra}"
            out.append(
                {
                    "word": word,
                    "pos": pos,
                    "label": label,
                    "definition": cdef,
                    "sims": sims,
                }
            )
    return out


def is_target(word: str, pos: str) -> bool:
    return 2 <= len(word) <= 3 and pos in {"名詞", "動詞"}


def load_seed(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_words(rows: list[dict]) -> None:
    fields = [
        "word_id",
        "canonical_word",
        "pos",
        "definition",
        "is_target_candidate",
    ]
    for out in (DATA / "seed_words.csv", DATA / "db_words.csv"):
        with out.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for r in rows:
                w.writerow(
                    {
                        **r,
                        "is_target_candidate": "TRUE"
                        if r["is_target_candidate"]
                        else "FALSE",
                    }
                )


def write_aliases(alias_map: OrderedDict[str, int]) -> None:
    rows = [{"alias_word": a, "word_id": wid} for a, wid in alias_map.items()]
    for out in (DATA / "seed_aliases.csv", DATA / "db_word_aliases.csv"):
        with out.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["alias_word", "word_id"])
            w.writeheader()
            w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", "-i", default="/tmp/wordshk/all.csv")
    ap.add_argument("--prefer-seed-below", type=int, default=200)
    args = ap.parse_args()
    path = Path(args.input)
    if not path.exists():
        print(f"找不到 {path}", file=sys.stderr)
        return 1

    print(f"解析 {path} …")
    entries = parse_entries(path)
    print(f"有效遊戲詞條：{len(entries)}")

    grouped: OrderedDict[str, dict] = OrderedDict()
    for e in entries:
        w = e["word"]
        if w not in grouped:
            grouped[w] = {
                "word": w,
                "pos": e["pos"],
                "label": e["label"],
                "definition": e["definition"],
                "sims": list(e["sims"]),
            }
        else:
            for s in e["sims"]:
                if s not in grouped[w]["sims"]:
                    grouped[w]["sims"].append(s)
            if e["label"] and e["label"] not in grouped[w]["label"]:
                grouped[w]["label"] = (grouped[w]["label"] + " " + e["label"]).strip()

    seed = load_seed(DATA / "seed_words.csv")
    curated = {
        r["canonical_word"].strip(): r
        for r in seed
        if int(r["word_id"]) < args.prefer_seed_below
    }

    demote = set(PREFER_CANONICAL.keys())
    canonical: list[dict] = []
    seen: set[str] = set()

    for w, r in curated.items():
        if w in demote and PREFER_CANONICAL.get(w) in grouped:
            continue
        seen.add(w)
        pos = grouped[w]["pos"] if w in grouped else (r.get("pos") or "名詞")
        definition = (r.get("definition") or "").strip()
        if w in grouped and (
            not definition or definition.startswith("常用詞彙：")
        ):
            definition = grouped[w]["definition"]
        canonical.append(
            {
                "canonical_word": w,
                "pos": pos,
                "definition": definition,
                "is_target_candidate": is_target(w, pos)
                or str(r.get("is_target_candidate", "")).upper()
                in {"TRUE", "1", "YES"},
            }
        )

    for w, item in grouped.items():
        if w in seen or w in demote:
            continue
        # 若 demote 目標本身不在表，保留原詞
        seen.add(w)
        canonical.append(
            {
                "canonical_word": w,
                "pos": item["pos"],
                "definition": item["definition"],
                "is_target_candidate": is_target(w, item["pos"]),
            }
        )

    for i, row in enumerate(canonical, start=1):
        row["word_id"] = str(i)
    word_to_id = {r["canonical_word"]: int(r["word_id"]) for r in canonical}

    alias_map: OrderedDict[str, int] = OrderedDict()

    def add_alias(alias: str, canonical_word: str) -> None:
        alias = alias.split(" / ")[0].strip()
        if not CJK.fullmatch(alias):
            return
        if alias == canonical_word or alias in GENERIC_ALIASES:
            return
        if alias in word_to_id:
            return
        wid = word_to_id.get(canonical_word)
        if wid is None:
            return
        alias_map.setdefault(alias, wid)

    for alias, canon in PREFER_CANONICAL.items():
        add_alias(alias, canon)

    for w, item in grouped.items():
        if w not in word_to_id:
            continue
        for s in item["sims"]:
            add_alias(s, w)
        for m in SYNONYM_PATTERN.findall(item["definition"]):
            add_alias(m, w)
        for m in SAME_AS.findall(item["definition"]):
            # 「結賬：同埋單」→ 結賬已 demote；若定義在 埋單 上則反向
            if m in word_to_id and w not in word_to_id:
                add_alias(w, m)
            elif m not in word_to_id:
                add_alias(m, w)

    # 保留舊 seed_aliases（以舊 id → 詞再映射）
    seed_aliases_path = DATA / "seed_aliases.csv"
    if seed_aliases_path.exists():
        old_id_to_word = {
            int(r["word_id"]): r["canonical_word"].strip() for r in seed
        }
        with seed_aliases_path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                a = (row.get("alias_word") or "").strip()
                try:
                    old_wid = int(row["word_id"])
                except (KeyError, ValueError, TypeError):
                    continue
                old_word = old_id_to_word.get(old_wid)
                if not old_word:
                    continue
                target = PREFER_CANONICAL.get(old_word, old_word)
                add_alias(a, target)

    write_words(canonical)
    write_aliases(alias_map)

    n_cand = sum(1 for r in canonical if r["is_target_candidate"])
    print(f"核心詞：{len(canonical)}（候選謎底 {n_cand}）")
    print(f"aliases：{len(alias_map)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
