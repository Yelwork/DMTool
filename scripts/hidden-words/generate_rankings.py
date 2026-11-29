#!/usr/bin/env python3
"""
離線計算 Cosine Similarity 排名 → 匯出 JSON／CSV 供前端或 DB 匯入

預設用較輕量的 multilingual MiniLM（有 sentence-transformers 時）。
正式環境可改：--model BAAI/bge-m3
無第三方套件時用 --lexical-only（純標準庫）。

用法：
  python3 generate_rankings.py --target 茶餐廳 --lexical-only
  python3 generate_rankings.py --target 雪櫃 --model BAAI/bge-m3
  python3 generate_rankings.py --date 2026-12-01 --target 茶餐廳 --hint "..."
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT / "data" / "hidden-words"


def build_embedding_prompt(word: str, definition: str) -> str:
    return f"香港廣東話詞彙：{word}。意思：{definition or ''}"


def build_card_prompt(word: str, pos: str, sense: dict) -> str:
    yue = sense.get("yue") or sense.get("definition") or ""
    eng = sense.get("eng") or ""
    eg = sense.get("eg") or ""
    bits = [f"{word} ({pos or '名詞'}): {yue}"]
    if eng:
        bits.append(eng)
    if eg:
        bits.append(f"例句: {eg}")
    return " | ".join(bits)


def percentile_display(rank: int, n: int, near_band: int = 30) -> float:
    """
    遊戲門檻 95%：謎底鄰近帶（預設前 30 名）顯示 95–100，
    之後先由 94 下滑，方便提示詞可以「够近」停關。
    """
    if rank <= 1:
        return 100.0
    if n <= 1:
        return 100.0
    near = min(near_band, max(2, n - 1))
    if rank <= near:
        if near <= 2:
            return 95.0
        t = (rank - 2) / (near - 2)
        return round(99.5 - t * 4.5, 2)  # 99.5 → 95
    rest = max(n - near, 1)
    t = (rank - near) / rest
    return round(max(0.0, 94.0 * (1.0 - t) ** 1.15), 2)


def read_words_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in rows:
        out.append(
            {
                "word_id": int(r["word_id"]),
                "canonical_word": r["canonical_word"].strip(),
                "definition": (r.get("definition") or "").strip(),
                "pos": (r.get("pos") or "").strip(),
                "is_target_candidate": str(r.get("is_target_candidate", "")).upper()
                in {"1", "TRUE", "YES", "Y"},
            }
        )
    return out


def read_aliases_csv(path: Path) -> dict[str, int]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return {r["alias_word"].strip(): int(r["word_id"]) for r in rows if r.get("alias_word")}


def read_culture_links(path: Path) -> dict[tuple[str, str], float]:
    """(a,b) → score；雙向邊會寫兩向。"""
    if not path.exists():
        return {}
    out: dict[tuple[str, str], float] = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            a = (row.get("from_word") or "").strip()
            b = (row.get("to_word") or "").strip()
            if not a or not b or a == b:
                continue
            score = max(0.0, min(1.0, float(row.get("score") or 0)))
            bi = str(row.get("bidirectional", "1")).strip() in {
                "1",
                "TRUE",
                "true",
                "yes",
            }
            out[(a, b)] = max(out.get((a, b), 0.0), score)
            if bi:
                out[(b, a)] = max(out.get((b, a), 0.0), score)
    return out


def lexical_char_grams(text: str) -> set[str]:
    grams: set[str] = set()
    for i, ch in enumerate(text):
        if "\u4e00" <= ch <= "\u9fff":
            grams.add(ch)
        if i + 1 < len(text):
            pair = text[i : i + 2]
            if any("\u4e00" <= c <= "\u9fff" for c in pair):
                grams.add(pair)
    return grams


def lexical_embeddings(vocab: list[dict]) -> list[list[float]]:
    """
    稀疏字元／bigram 向量：只存非零索引權重，避免 n×dim 稠密矩陣 OOM。
    回傳格式與 dense 相容：每個向量為「交替 [index, weight, ...]」壓縮列，
    並在 generate_ranking 用 lexical_sparse_dot 處理。
    為保持既有呼叫端，實際改走 generate_ranking_lexical。
    """
    # 佔位：正式路徑見 generate_ranking_lexical
    return [[] for _ in vocab]


def lexical_sparse_sim(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / math.sqrt(len(a) * len(b))


def generate_ranking_lexical(
    target_word: str,
    vocab: list[dict],
    culture_links: dict[tuple[str, str], float] | None = None,
) -> list[dict]:
    """O(n) 稀疏字元相似度，唔起稠密矩陣。"""
    target_idx = next(
        (i for i, r in enumerate(vocab) if r["canonical_word"] == target_word), None
    )
    if target_idx is None:
        raise ValueError(f"謎底 '{target_word}' 不在詞庫中！")
    culture_links = culture_links or {}
    docs = [
        lexical_char_grams(
            build_embedding_prompt(r["canonical_word"], r["definition"])
        )
        for r in vocab
    ]
    target_grams = docs[target_idx]
    scored = []
    for i, row in enumerate(vocab):
        word = row["canonical_word"]
        if word == target_word:
            sim = 1.0
            culture = None
        else:
            sem = round(lexical_sparse_sim(docs[i], target_grams), 6)
            culture = culture_links.get((word, target_word))
            sim = max(sem, culture) if culture is not None else sem
            sim = round(sim, 6)
        scored.append(
            {
                "word_id": row["word_id"],
                "canonical_word": word,
                "similarity_score": sim,
                "culture_boost": bool(
                    culture is not None
                    and word != target_word
                    and sim == round(culture or 0, 6)
                ),
            }
        )
    scored.sort(key=lambda r: (-r["similarity_score"], r["word_id"]))
    n = len(scored)
    for i, row in enumerate(scored):
        row["rank"] = i + 1
        base = percentile_display(row["rank"], n)
        edge = culture_links.get((row["canonical_word"], target_word))
        if (
            edge is not None
            and row["canonical_word"] != target_word
            and edge >= 0.9
        ):
            row["display_percent"] = round(max(base, edge * 100), 2)
        else:
            row["display_percent"] = base
    return scored


def encode_with_model(
    vocab: list[dict],
    model_name: str,
    *,
    hybrid: dict | None = None,
    cache_path: Path | None = None,
) -> list[list[float]]:
    import numpy as np
    from sentence_transformers import SentenceTransformer

    if cache_path and cache_path.exists():
        print(f"載入 embedding 快取：{cache_path}")
        arr = np.load(cache_path)
        if len(arr) == len(vocab):
            return [list(map(float, row)) for row in arr]
        print("快取長度唔啱詞庫，重新計算…")

    print(f"正在載入模型：{model_name} ...")
    model = SentenceTransformer(model_name)
    senses = (hybrid or {}).get("senses") or {}
    prompts = []
    for r in vocab:
        w = r["canonical_word"]
        ss = senses.get(w) or []
        if ss:
            # 用第一個義項卡片；多義項 max 喺 generate 時可再擴
            prompts.append(build_card_prompt(w, r.get("pos") or "名詞", ss[0]))
        else:
            prompts.append(build_embedding_prompt(w, r["definition"]))
    print("正在計算詞庫語意向量（詞典卡片）...")
    embeddings = model.encode(prompts, normalize_embeddings=True, show_progress_bar=True)
    arr = np.asarray(embeddings)
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        np.save(cache_path, arr)
        print(f"已寫入快取：{cache_path} ({cache_path.stat().st_size} bytes)")
    return [list(map(float, row)) for row in arr]


def dot(a: list[float], b: list[float]) -> float:
    n = min(len(a), len(b))
    return sum(a[i] * b[i] for i in range(n))


def generate_ranking(
    target_word: str,
    vocab: list[dict],
    embeddings: list[list[float]],
    culture_links: dict[tuple[str, str], float] | None = None,
) -> list[dict]:
    target_idx = next(
        (i for i, r in enumerate(vocab) if r["canonical_word"] == target_word), None
    )
    if target_idx is None:
        raise ValueError(f"謎底 '{target_word}' 不在詞庫中！")
    target_vec = embeddings[target_idx]
    culture_links = culture_links or {}
    scored = []
    for i, row in enumerate(vocab):
        word = row["canonical_word"]
        if word == target_word:
            sim = 1.0
            culture = None
        else:
            sem = round(dot(embeddings[i], target_vec), 6)
            culture = culture_links.get((word, target_word))
            # final = max(semantic, culture_edge)；無邊則純語意
            sim = max(sem, culture) if culture is not None else sem
            sim = round(sim, 6)
        scored.append(
            {
                "word_id": row["word_id"],
                "canonical_word": word,
                "similarity_score": sim,
                "culture_boost": culture is not None
                and word != target_word
                and culture >= (culture_links.get((word, target_word)) or 0)
                and sim == round(culture or 0, 6),
            }
        )
    scored.sort(key=lambda r: (-r["similarity_score"], r["word_id"]))
    n = len(scored)
    for i, row in enumerate(scored):
        row["rank"] = i + 1
        base = percentile_display(row["rank"], n)
        edge = culture_links.get((row["canonical_word"], target_word))
        # 鄰近帶保證 ≥95；高置信邊再取 max，唔會反過來比後排更低
        if (
            edge is not None
            and row["canonical_word"] != target_word
            and edge >= 0.9
        ):
            row["display_percent"] = round(max(base, edge * 100), 2)
        else:
            row["display_percent"] = base
    return scored


def export_client_bundle(
    out_dir: Path,
    puzzle_date: str,
    target_word: str,
    hint: str,
    ranking: list[dict],
    aliases: dict[str, int],
    vocab: list[dict],
) -> Path:
    id_to_canonical = {r["word_id"]: r["canonical_word"] for r in vocab}
    by_id = {}
    by_word = {}
    for row in ranking:
        entry = {
            "rank": int(row["rank"]),
            "score": float(row["similarity_score"]),
            "percent": float(row["display_percent"]),
            "canonical": row["canonical_word"],
        }
        by_id[str(row["word_id"])] = entry
        by_word[row["canonical_word"]] = entry

    alias_map = {
        a: int(wid) for a, wid in aliases.items() if int(wid) in id_to_canonical
    }
    for wid, word in id_to_canonical.items():
        alias_map[word] = wid

    target_word_id = next(
        r["word_id"] for r in vocab if r["canonical_word"] == target_word
    )
    payload = {
        "puzzle_date": puzzle_date,
        "target_word": target_word,
        "target_word_id": int(target_word_id),
        "hint_text": hint,
        "vocab_size": len(ranking),
        "aliases": alias_map,
        "rankings_by_word_id": by_id,
        "rankings_by_word": by_word,
    }
    puzzles_dir = out_dir / "puzzles"
    puzzles_dir.mkdir(parents=True, exist_ok=True)
    out_path = puzzles_dir / f"{puzzle_date}.json"
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    out_path.write_text(text, encoding="utf-8")
    (puzzles_dir / "latest.json").write_text(text, encoding="utf-8")
    return out_path


def resolve_words_csv(data_dir: Path) -> Path:
    for name in ("db_words.csv", "seed_words.csv"):
        p = data_dir / name
        if p.exists():
            return p
    raise FileNotFoundError(f"{data_dir} 找不到 db_words.csv 或 seed_words.csv")


def resolve_aliases_csv(data_dir: Path) -> Path:
    for name in ("db_word_aliases.csv", "seed_aliases.csv"):
        p = data_dir / name
        if p.exists():
            return p
    return data_dir / "seed_aliases.csv"


def main() -> int:
    parser = argparse.ArgumentParser(description="產生每日謎題排名表")
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA))
    parser.add_argument("--target", default="茶餐廳", help="謎底標準詞")
    parser.add_argument("--date", default="2026-12-01", help="謎題日期 YYYY-MM-DD")
    parser.add_argument("--hint", default="", help="廣東話提示文字")
    parser.add_argument(
        "--model",
        default="paraphrase-multilingual-MiniLM-L12-v2",
        help="sentence-transformers 模型名；正式可用 BAAI/bge-m3",
    )
    parser.add_argument(
        "--lexical-only",
        action="store_true",
        help="純標準庫字符特徵（煙測／無 pip）",
    )
    parser.add_argument(
        "--hybrid",
        action="store_true",
        help="用 hybrid_index 卡片文字（多義項）做 lexical ranking；唔使 GPU",
    )
    parser.add_argument(
        "--cache-embeddings",
        default="",
        help="embedding .npy 快取路徑（BGE-M3／MiniLM 可重用）",
    )
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    words_csv = resolve_words_csv(data_dir)
    aliases_csv = resolve_aliases_csv(data_dir)
    print(f"詞庫：{words_csv.name}；aliases：{aliases_csv.name}")

    vocab = read_words_csv(words_csv)
    aliases = read_aliases_csv(aliases_csv)
    culture_csv = data_dir / "seed_culture_links.csv"
    culture_links = read_culture_links(culture_csv)
    words_set = {r["canonical_word"] for r in vocab}
    hybrid_path = data_dir / "hybrid_index.json"
    hybrid = None
    if hybrid_path.exists() and (args.hybrid or not args.lexical_only):
        hybrid = json.loads(hybrid_path.read_text(encoding="utf-8"))
        print(f"已載入 hybrid_index：{hybrid.get('stats')}")

    if args.target not in words_set:
        if args.target in aliases:
            wid = aliases[args.target]
            args.target = next(
                r["canonical_word"] for r in vocab if r["word_id"] == wid
            )
            print(f"謎底自 alias 解析為：{args.target}")
        else:
            print(f"謎底不在詞庫：{args.target}", file=sys.stderr)
            return 1

    if culture_links:
        print(f"已載入 culture_links：{len(culture_links)} 向")

    if args.hybrid or args.lexical_only:
        # hybrid：用卡片 yue+eng 取代單行 definition 再走 lexical
        if args.hybrid and hybrid:
            senses = hybrid.get("senses") or {}
            enriched = []
            for r in vocab:
                w = r["canonical_word"]
                ss = senses.get(w) or []
                if ss:
                    defs = "；".join(
                        filter(
                            None,
                            [
                                (s.get("yue") or "")
                                + ((" / " + s["eng"]) if s.get("eng") else "")
                                for s in ss[:3]
                            ],
                        )
                    )
                    enriched.append({**r, "definition": defs or r["definition"]})
                else:
                    enriched.append(r)
            vocab_for_lex = enriched
            print("使用 hybrid 卡片 lexical ranking…")
        else:
            vocab_for_lex = vocab
            print("使用 lexical-only 稀疏相似度（煙測）...")
        ranking = generate_ranking_lexical(args.target, vocab_for_lex, culture_links)
    else:
        try:
            cache = Path(args.cache_embeddings) if args.cache_embeddings else (
                data_dir / "cache" / f"emb_{(args.model or '').replace('/', '_')}.npy"
            )
            embeddings = encode_with_model(
                vocab, args.model, hybrid=hybrid, cache_path=cache
            )
            ranking = generate_ranking(
                args.target, vocab, embeddings, culture_links
            )
        except Exception as exc:  # noqa: BLE001
            print(f"模型載入失敗（{exc}），改用 lexical-only...", file=sys.stderr)
            ranking = generate_ranking_lexical(args.target, vocab, culture_links)
    print(f"\n=== 謎底：【{args.target}】前 15 名 ===")
    print(f"{'rank':>4} {'id':>4} {'word':<10} {'score':>8} {'%':>7}")
    for row in ranking[:15]:
        print(
            f"{row['rank']:4d} {row['word_id']:4d} {row['canonical_word']:<10} "
            f"{row['similarity_score']:8.4f} {row['display_percent']:7.2f}"
        )

    ranking_csv = data_dir / f"puzzle_rankings_{args.date}.csv"
    with ranking_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "rank",
                "word_id",
                "canonical_word",
                "similarity_score",
                "display_percent",
                "culture_boost",
            ],
            extrasaction="ignore",
        )
        w.writeheader()
        w.writerows(ranking)

    out_json = export_client_bundle(
        data_dir,
        args.date,
        args.target,
        args.hint
        or f"今日謎底同「{args.target}」同一個語意圈，試下用日常廣東話猜啦。",
        ranking,
        aliases,
        vocab,
    )
    print(f"\n已匯出：{ranking_csv}")
    print(f"已匯出：{out_json}")
    print(f"已更新：{data_dir / 'puzzles' / 'latest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
