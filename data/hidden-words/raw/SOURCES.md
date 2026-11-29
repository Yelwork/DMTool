# 詞庫來源

## 已下載（經 GitHub 鏡像）
- `wordslist.csv`：來自 [wordshk/zilib](https://github.com/wordshk/zilib) `lists/wordslist.csv`
  - 上游：https://words.hk/faiman/analysis/wordslist/

## 用戶提供（本機上傳，未提交 raw）
- `wordpos.csv`：詞性回填（見 `apply_wordpos.py`）
- `all.csv`（粵典完整匯出，分片合併）：見 `import_all_csv.py`
  - 授權：https://words.hk/base/hoifong/ — **請勿把原始 all.csv / wordpos 提交進公開 repo**
  - 本機合併後：
    `python3 scripts/hidden-words/import_all_csv.py -i /path/to/all.csv`
    `python3 scripts/hidden-words/generate_rankings.py --target 茶餐廳 --lexical-only`

## 產出
- `seed_words.csv` / `db_words.csv`：清洗後核心詞（**只用名詞** + 釋義）
- `seed_aliases.csv` / `db_word_aliases.csv`：同義／書面語映射（如 冰箱→雪櫃）
- 隱藏詞／提示詞候選亦限名詞

請標註來源：words.hk（Non-Commercial Open Data）。
