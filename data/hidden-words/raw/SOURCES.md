# 詞庫來源

## 已下載（經 GitHub 鏡像）
- `wordslist.csv`：來自 [wordshk/zilib](https://github.com/wordshk/zilib) `lists/wordslist.csv`
  - 上游：https://words.hk/faiman/analysis/wordslist/
  - 約 5 萬詞頭＋拼音；**無詞性／釋義**
- 篩選：與 jieba 常用詞頻交集（預設 freq≥80），並保留本 repo 種子詞

## 用戶提供（本機上傳，未提交 raw）
- `wordpos.csv`（粵典詞性表）：用於 `scripts/hidden-words/apply_wordpos.py` 回填 `seed_words.csv` 的 pos
  - 授權標頭要求符合 https://words.hk/base/hoifong/ ，**請勿把原始 wordpos 提交進公開 repo**
  - 用法：解壓後  
    `python3 scripts/hidden-words/apply_wordpos.py --wordpos /path/to/wordpos.csv`

## 仍缺
- 完整粵典 `https://words.hk/static/all.csv.gz`（含釋義／標籤；本 Cloud Agent 網絡不允許連 words.hk）
- 請本機下載後放到 `data/hidden-words/raw/all.csv`，再跑：  
  `python3 scripts/hidden-words/clean_wordshk.py -i data/hidden-words/raw/all.csv`

請標註來源：words.hk（Non-Commercial Open Data / wordslist 為 public domain 快照）。
