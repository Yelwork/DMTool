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


def lexical_embeddings(vocab: list[dict]) -> list[list[float]]:
    vocab_index: dict[str, int] = {}
    docs: list[set[str]] = []
    for row in vocab:
        text = build_embedding_prompt(row["canonical_word"], row["definition"])
        grams: set[str] = set()
        for i, ch in enumerate(text):
            if "\u4e00" <= ch <= "\u9fff":
                grams.add(ch)
            if i + 1 < len(text):
                grams.add(text[i : i + 2])
        docs.append(grams)
        for g in grams:
            if g not in vocab_index:
                vocab_index[g] = len(vocab_index)
    dim = max(len(vocab_index), 1)
    mat: list[list[float]] = []
    for grams in docs:
        vec = [0.0] * dim
        for g in grams:
            vec[vocab_index[g]] = 1.0
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        mat.append([x / norm for x in vec])
    return mat


def encode_with_model(vocab: list[dict], model_name: str) -> list[list[float]]:
    import numpy as np
    from sentence_transformers import SentenceTransformer

    print(f"正在載入模型：{model_name} ...")
    model = SentenceTransformer(model_name)
    prompts = [
        build_embedding_prompt(r["canonical_word"], r["definition"]) for r in vocab
    ]
    print("正在計算詞庫語意向量...")
    embeddings = model.encode(prompts, normalize_embeddings=True, show_progress_bar=True)
    return [list(map(float, row)) for row in np.asarray(embeddings)]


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
    text = json.dumps(payload, ensure_ascii=False, indent=2)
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

    if args.lexical_only:
        print("使用 lexical-only 後備向量（煙測）...")
        embeddings = lexical_embeddings(vocab)
    else:
        try:
            embeddings = encode_with_model(vocab, args.model)
        except Exception as exc:  # noqa: BLE001
            print(f"模型載入失敗（{exc}），改用 lexical-only...", file=sys.stderr)
            embeddings = lexical_embeddings(vocab)

    if culture_links:
        print(f"已載入 culture_links：{len(culture_links)} 向")
    ranking = generate_ranking(args.target, vocab, embeddings, culture_links)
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
