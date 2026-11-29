# 詞庫來源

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
