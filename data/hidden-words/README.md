# 隱藏詞語／每日謎題 — 詞庫與排名

架構：**詞庫主檔（靜態）** 與 **每日排名表（動態生成）** 分離。查猜時優先 `aliases → word_id → puzzle_rankings`（O(1)）；詞庫外再 embedding + 二分推算排名。

## 資料表（Postgres / SQLite / Supabase）

見 [`schema.sql`](./schema.sql)：

| 表 | 用途 |
|---|---|
| `words` | 標準詞 + 釋義 + embedding |
| `word_aliases` | 冰箱→雪櫃 等同義／異體映射 |
| `puzzles` | 每日謎底 |
| `puzzle_rankings` | 預計算 rank + similarity + display_percent |
| `culture_links` | **稀疏**港式俚語邊（波→乳房=0.97）；唔用全域 culture 權重 |

## 本 repo 靜態站路徑

GitHub Pages 無 Postgres，離線腳本匯出 JSON 供前端載入：

- `seed_words.csv` / `seed_aliases.csv` — 內建香港詞種子（無粵典 CSV 亦可煙測）
- `seed_culture_links.csv` / `culture_links.json` — 稀疏俚語聯想（`final = max(semantic, culture)`）
- `db_words.csv` / `db_word_aliases.csv` — `clean_wordshk.py` 產出
- `puzzles/YYYY-MM-DD.json`、`puzzles/latest.json` — 前端 O(1) 查排名

## 離線管線

```bash
# 1)（可選）清洗《粵典》CSV
pip install -r scripts/hidden-words/requirements.txt
python3 scripts/hidden-words/clean_wordshk.py -i words_hk_raw.csv

# 2) 產生每日排名（正式建議 BGE-M3；煙測可用 --lexical-only）
python3 scripts/hidden-words/generate_rankings.py \
  --target 茶餐廳 --date 2026-12-01 \
  --hint "呢度有菠蘿油同絲襪奶茶" \
  --model paraphrase-multilingual-MiniLM-L12-v2

# 正式中文／粵語：
#   --model BAAI/bge-m3
```

## 四層混合評分（words.hk）

前端 `js/hidden-words.js` 載入 `hybrid_index.json`：

1. **圖譜層**：culture／詞典交叉引用（即係／#／sim）／粵拼同音／多義項 max-pool  
2. **雙語卡片向量**：對 sense card（詞 + yue + eng + 例句）embedding，義項配對取 max  
3. **港式文化覆寫**：`culture_links.json`（茶餐廳／港片／俗語等）  
4. **Sigmoid 校準**：中心 0.46、k=12 → 1%–98%（同義 99–100）

```bash
# 本機有粵典 all.csv（勿提交 raw）時重建索引：
python3 scripts/hidden-words/build_hybrid_index.py --all-csv /path/to/all.csv
python3 scripts/hidden-words/export_culture_links.py
python3 -u scripts/hidden-words/build_neighbor_index.py --top-k 192
python3 scripts/hidden-words/demo_hybrid_score.py --target 軌道

# 有 GPU／可連 HuggingFace 時：
python3 scripts/hidden-words/generate_rankings.py --target 軌道 --model BAAI/bge-m3 \
  --cache-embeddings data/hidden-words/cache/emb_bge-m3.npy
```

`neighbor_index.json`：每詞 Top-K 鄰居 percent，遊戲內 **O(1) 查表**（唔使等 embedding）。  
BGE-M3 全庫向量仍建議本機跑；`generate_rankings.py` 已支援卡片 prompt + `.npy` 快取。

## 調校備註

- **唔好**把 culture 做成全域權重 0.5（會抬高足球／波鞋等噪音）
- **display_percent**：前約 30 名落在 **95–100%**（配合停關門檻）；其後先下滑；高置信 culture 邊取 max
- **同義詞去重**：主表只留道地寫法（雪櫃），書面語／普通話寫法進 aliases
- **擴充詞庫**：`python3 scripts/hidden-words/expand_vocab.py`（種子約 300+；完整粵典仍需 `clean_wordshk.py`）
