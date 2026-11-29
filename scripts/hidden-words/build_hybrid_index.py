#!/usr/bin/env python3
"""
Build 4-layer hybrid index from words.hk exports (local all.csv + wordslist).

Outputs data/hidden-words/hybrid_index.json for the player:
  - senses[] per headword (polysemy max-pool)
  - jyutping + exact/near homophone groups
  - cross_refs from (sim:) / 即係 / #refs

Does NOT commit raw all.csv (words.hk licence). Pass --all-csv explicitly.

Usage:
  python3 scripts/hidden-words/build_hybrid_index.py \\
    --all-csv /tmp/wordshk/all.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "hidden-words"

TAG_RE = re.compile(r"\(([^:\n)]+):([^)]*)\)")
YUE_RE = re.compile(r"(?m)^yue:(.+)$")
ENG_RE = re.compile(r"(?m)^eng:(.+)$")
EG_YUE_RE = re.compile(r"(?ms)<eg>\s*yue:(.+?)(?:\neng:|</eg>|$)")
HASH_REF = re.compile(r"#([\u4e00-\u9fff]{1,6})")
SYN = re.compile(r"(?:即係|又叫|書面語：|亦作|同「)[『「\"']?([\u4e00-\u9fff]{2,4})")
CJK = re.compile(r"^[\u4e00-\u9fff]{1,8}$")


def parse_head(cell: str) -> str:
    head = (cell or "").split(":", 1)[0].strip()
    if " / " in head:
        head = head.split(" / ", 1)[0].strip()
    return head


def parse_jyutping(cell: str) -> str:
    parts = (cell or "").split(":", 1)
    return parts[1].strip() if len(parts) > 1 else ""


def clean_def(text: str) -> str:
    text = str(text or "")
    text = re.sub(r"#([^\s#，。；、（）]+)", r"\1", text)
    text = re.split(r"（量詞|eg\.|例：|例子：", text)[0]
    text = re.sub(r"（.*?）|\(.*?\)", "", text)
    return text.strip(" ；;。，,")


def tone_strip(jp: str) -> str:
    return re.sub(r"[1-6]", "", jp or "")


def load_seed(path: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            w = (row.get("canonical_word") or "").strip()
            if w:
                out[w] = row
    return out


def card_text(word: str, pos: str, sense: dict) -> str:
    yue = sense.get("yue") or ""
    eng = sense.get("eng") or ""
    eg = sense.get("eg") or ""
    bits = [f"{word} ({pos or '詞'}): {yue}"]
    if eng:
        bits.append(eng)
    if eg:
        bits.append(f"例句: {eg}")
    return " | ".join(bits)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all-csv", required=True, help="Local words.hk all.csv (not committed)")
    ap.add_argument("--wordslist", default=str(DATA / "raw" / "wordslist.csv"))
    ap.add_argument("--seed", default=str(DATA / "seed_words.csv"))
    ap.add_argument("--out", default=str(DATA / "hybrid_index.json"))
    args = ap.parse_args()

    seed = load_seed(Path(args.seed))
    senses: dict[str, list[dict]] = defaultdict(list)
    seen_sense: dict[str, set[str]] = defaultdict(set)
    cross: set[tuple[str, str]] = set()
    pos_map: dict[str, str] = {}
    jp_from_all: dict[str, str] = {}

    all_path = Path(args.all_csv)
    if not all_path.exists():
        print(f"missing {all_path}")
        return 1

    with all_path.open(encoding="utf-8", newline="") as f:
        for row in csv.reader(f):
            if len(row) < 3 or not (row[0] or "").isdigit():
                continue
            word = parse_head(row[1] or "")
            if word not in seed:
                continue
            jp = parse_jyutping(row[1] or "")
            if jp and word not in jp_from_all:
                jp_from_all[word] = jp
            content = row[2] or ""
            tags = TAG_RE.findall(content)
            poses = [v for k, v in tags if k == "pos"]
            pos = poses[0] if poses else (seed[word].get("pos") or "")
            if word not in pos_map and pos:
                pos_map[word] = pos
            for k, v in tags:
                if k == "sim":
                    sim = (v or "").strip()
                    if CJK.fullmatch(sim) and sim in seed and sim != word:
                        cross.add((word, sim))
                        cross.add((sim, word))

            parts = re.split(r"\n----\n|----", content)
            for part in parts:
                yues = YUE_RE.findall(part)
                if not yues:
                    continue
                engs = ENG_RE.findall(part)
                egs = EG_YUE_RE.findall(part)
                yue_raw = yues[0]
                yue = clean_def(yue_raw)
                eng = clean_def(engs[0]) if engs else ""
                eg = clean_def(egs[0]) if egs else ""
                if len(yue) < 2:
                    continue
                key = yue + "||" + eng
                if key in seen_sense[word]:
                    continue
                seen_sense[word].add(key)
                sense = {"yue": yue, "eng": eng, "eg": eg}
                sense["card"] = card_text(word, pos_map.get(word) or pos or "名詞", sense)
                senses[word].append(sense)
                for m in HASH_REF.findall(yue_raw):
                    if len(m) >= 2 and m in seed and m != word:
                        cross.add((word, m))
                        cross.add((m, word))
                for m in SYN.findall(yue):
                    if m in seed and m != word:
                        cross.add((word, m))
                        cross.add((m, word))

    # Fill missing senses from seed definition
    for w, row in seed.items():
        if senses[w]:
            continue
        d = (row.get("definition") or "").strip()
        if len(d) >= 2:
            sense = {"yue": d, "eng": "", "eg": ""}
            sense["card"] = card_text(w, row.get("pos") or "名詞", sense)
            senses[w].append(sense)

    # Jyutping: prefer wordslist, fallback all.csv
    jyutping: dict[str, str] = {}
    wl = Path(args.wordslist)
    if wl.exists():
        with wl.open(encoding="utf-8", newline="") as f:
            r = csv.reader(f)
            next(r, None)
            for row in r:
                if not row:
                    continue
                w = row[0].strip()
                if w in seed and w not in jyutping and len(row) > 1:
                    jyutping[w] = row[1].strip()
    for w, jp in jp_from_all.items():
        jyutping.setdefault(w, jp)

    exact: dict[str, list[str]] = defaultdict(list)
    near: dict[str, list[str]] = defaultdict(list)
    for w, jp in jyutping.items():
        if not jp:
            continue
        exact[jp].append(w)
        near[tone_strip(jp)].append(w)
    homo_exact = {k: sorted(set(v)) for k, v in exact.items() if len(set(v)) > 1}
    homo_near = {k: sorted(set(v)) for k, v in near.items() if len(set(v)) > 1}

    cross_refs = [
        {"a": a, "b": b, "percent": 96}
        for a, b in sorted(cross)
        if a < b  # store undirected once; client mirrors
    ]

    payload = {
        "version": 1,
        "description": "words.hk 4-layer hybrid index (senses / jyutping / cross-refs)",
        "stats": {
            "seed_words": len(seed),
            "sense_words": sum(1 for w in senses if senses[w]),
            "sense_count": sum(len(v) for v in senses.values()),
            "jyutping": len(jyutping),
            "homo_exact_groups": len(homo_exact),
            "homo_near_groups": len(homo_near),
            "cross_ref_pairs": len(cross_refs),
        },
        "jyutping": jyutping,
        "homo_exact": homo_exact,
        "homo_near": homo_near,
        "cross_refs": cross_refs,
        "senses": {w: senses[w] for w in sorted(senses) if senses[w]},
    }

    out = Path(args.out)
    out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps(payload["stats"], ensure_ascii=False, indent=2))
    print(f"wrote {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
