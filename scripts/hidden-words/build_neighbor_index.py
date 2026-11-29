#!/usr/bin/env python3
"""
Build sparse Top-K neighbor percent tables from hybrid_index + culture.

Fast path: candidates = culture/cross/jyutping ∪ bigram-overlap (capped).
No GPU. Output: data/hidden-words/neighbor_index.json

  python3 -u scripts/hidden-words/build_neighbor_index.py --top-k 192
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "hidden-words"


def norm(s: str) -> str:
    return re.sub(r"\s+", "", (s or "").strip().lower())


def tone_strip(jp: str) -> str:
    return re.sub(r"[1-6]", "", jp or "")


def bigrams(text: str) -> set[str]:
    t = norm(text)
    return {t[i : i + 2] for i in range(len(t) - 1)} if len(t) >= 2 else ({t} if t else set())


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
    return inter / math.sqrt(len(a) * len(b)) if inter else 0.0


def map_def(c: float) -> int:
    if c >= 0.42:
        return min(98, round(95 + ((c - 0.42) / 0.58) * 3))
    if c >= 0.28:
        return round(80 + ((c - 0.28) / 0.14) * 15)
    if c >= 0.18:
        return round(55 + ((c - 0.18) / 0.1) * 25)
    if c >= 0.1:
        return round(30 + ((c - 0.1) / 0.08) * 25)
    return round(max(0, min(98, c * 200)))


def calibrate(cos: float, bonus: float = 0.0) -> int:
    raw = min(1.0, max(0.0, cos + bonus))
    sigmoid = 1 / (1 + math.exp(-12.0 * (raw - 0.46)))
    return min(98, max(1, round(sigmoid * 98)))


def load_culture(path: Path) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = {}
    if not path.exists():
        return out
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            a = (row.get("from_word") or "").strip()
            b = (row.get("to_word") or "").strip()
            if not a or not b or a == b:
                continue
            pct = int(round(max(0.0, min(1.0, float(row.get("score") or 0))) * 100))
            bi = str(row.get("bidirectional", "1")).strip() in {"1", "TRUE", "true", "yes"}
            out[(a, b)] = max(out.get((a, b), 0), pct)
            if bi:
                out[(b, a)] = max(out.get((b, a), 0), pct)
    return out


def pair_pct(ha: str, da: str, ea: str, hb: str, db: str, eb: str) -> int:
    best = 0
    if norm(ha) and norm(ha) in norm(db):
        best = max(best, 93)
    if norm(hb) and norm(hb) in norm(da):
        best = max(best, 58)
    best = max(
        best,
        map_def(
            max(
                set_cos(feature_grams(ha), feature_grams(db)) if db else 0.0,
                set_cos(feature_grams(hb), feature_grams(da)) if da else 0.0,
            )
        ),
    )
    best = max(
        best,
        map_def(
            set_cos(feature_grams(ha + da + ea), feature_grams(hb + db + eb))
        ),
    )
    return best


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hybrid", default=str(DATA / "hybrid_index.json"))
    ap.add_argument("--culture", default=str(DATA / "seed_culture_links.csv"))
    ap.add_argument("--out", default=str(DATA / "neighbor_index.json"))
    ap.add_argument("--top-k", type=int, default=192)
    ap.add_argument("--cand-cap", type=int, default=500)
    args = ap.parse_args()

    t0 = time.time()
    print("loading hybrid…", flush=True)
    hybrid = json.loads(Path(args.hybrid).read_text(encoding="utf-8"))
    senses: dict[str, list] = hybrid.get("senses") or {}
    jyutping: dict[str, str] = hybrid.get("jyutping") or {}
    words = sorted(senses.keys())
    wset = set(words)
    print(f"words={len(words)}", flush=True)

    culture = load_culture(Path(args.culture))
    xref: dict[tuple[str, str], int] = {}
    for e in hybrid.get("cross_refs") or []:
        a, b, pct = e["a"], e["b"], int(e.get("percent") or 96)
        xref[(a, b)] = pct
        xref[(b, a)] = pct

    # Flatten first sense texts for speed
    yue: dict[str, str] = {}
    eng: dict[str, str] = {}
    grams: dict[str, set[str]] = {}
    bgs: dict[str, set[str]] = {}
    inv: dict[str, list[str]] = defaultdict(list)
    for w in words:
        ss = senses.get(w) or []
        # merge up to 2 senses into one scoring string
        ys, es = [], []
        for s in ss[:2]:
            if s.get("yue"):
                ys.append(s["yue"])
            if s.get("eng"):
                es.append(s["eng"])
        yue[w] = "；".join(ys) or w
        eng[w] = " / ".join(es)
        g = feature_grams(w + yue[w] + eng[w])
        grams[w] = g
        bg = {x for x in bigrams(w + yue[w]) if len(x) == 2}
        bgs[w] = bg
        for gram in bg:
            inv[gram].append(w)

    exact_groups: dict[str, list[str]] = defaultdict(list)
    near_groups: dict[str, list[str]] = defaultdict(list)
    for w, jp in jyutping.items():
        if w in wset and jp:
            exact_groups[jp].append(w)
            near_groups[tone_strip(jp)].append(w)

    seeds: dict[str, set[str]] = defaultdict(set)
    for (a, b) in list(culture) + list(xref):
        if a in wset and b in wset:
            seeds[a].add(b)
    for group in list(exact_groups.values()) + list(near_groups.values()):
        if len(group) < 2:
            continue
        for w in group:
            if w in wset:
                seeds[w].update(x for x in group if x != w and x in wset)

    top_k, cap = args.top_k, args.cand_cap
    out_top: dict[str, list[list]] = {}

    for i, target in enumerate(words):
        cand: set[str] = set(seeds.get(target) or ())
        for gram in bgs[target]:
            bucket = inv.get(gram) or []
            if len(bucket) > 1200:
                continue
            cand.update(bucket)
        cand.discard(target)
        if len(cand) > cap:
            # keep seeds + highest bigram overlap
            seeded = set(seeds.get(target) or ())
            rest = list(cand - seeded)
            rest.sort(key=lambda h: -len(bgs[h] & bgs[target]))
            cand = seeded | set(rest[: max(0, cap - len(seeded))])

        tg, ty, te = grams[target], yue[target], eng[target]
        t_jp = jyutping.get(target) or ""
        scored: list[tuple[int, str]] = []
        for hint in cand:
            best = max(culture.get((hint, target), 0), xref.get((hint, target), 0))
            h_jp = jyutping.get(hint) or ""
            if t_jp and h_jp and t_jp == h_jp:
                best = max(best, 92)
            elif t_jp and h_jp and tone_strip(t_jp) == tone_strip(h_jp):
                best = max(best, calibrate(set_cos(grams[hint], tg), 0.15))
            best = max(best, pair_pct(hint, yue[hint], eng[hint], target, ty, te))
            if best >= 25:
                scored.append((best, hint))

        scored.sort(key=lambda x: (-x[0], x[1]))
        out_top[target] = [[w, p] for p, w in scored[:top_k]]

        if (i + 1) % 200 == 0 or i == 0:
            print(
                f"  {i+1}/{len(words)} elapsed={time.time()-t0:.1f}s cand={len(cand)}",
                flush=True,
            )

    payload = {
        "version": 1,
        "description": "Sparse Top-K hybrid neighbor percents (words.hk layers, no GPU)",
        "top_k": top_k,
        "stats": {
            "words": len(words),
            "built_s": round(time.time() - t0, 1),
            "avg_neighbors": round(
                sum(len(v) for v in out_top.values()) / max(1, len(out_top)), 1
            ),
        },
        "top": out_top,
    }
    out = Path(args.out)
    out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps(payload["stats"], ensure_ascii=False, indent=2), flush=True)
    print(f"wrote {out} ({out.stat().st_size} bytes)", flush=True)
    for sample in ("軌道", "雪櫃", "茶餐廳", "菠蘿油"):
        print(sample, "→", (out_top.get(sample) or [])[:10], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
