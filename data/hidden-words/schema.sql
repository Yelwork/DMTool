-- 隱藏詞語／每日謎題：詞庫主檔（靜態）與每日排名表（動態）分離
-- 相容 PostgreSQL / SQLite / Supabase
-- PostgreSQL 可用 pgvector：embedding VECTOR(1024) 取代 JSONB

-- 1. 核心標準詞庫
CREATE TABLE IF NOT EXISTS words (
    word_id INTEGER PRIMARY KEY,                 -- SQLite: INTEGER PK；Postgres 可用 SERIAL
    canonical_word VARCHAR(50) UNIQUE NOT NULL,  -- 標準詞，例如：雪櫃
    pos VARCHAR(20),                             -- 名詞/動詞/形容詞
    definition TEXT,                             -- 粵典簡明釋義（供 Embedding 語境）
    is_target_candidate BOOLEAN DEFAULT TRUE,    -- 是否適合作每日謎底
    embedding TEXT,                              -- JSON 陣列；Postgres 可改 JSONB / vector(1024)
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. 同義詞／異形詞／書面語映射（查詢先走這張表）
CREATE TABLE IF NOT EXISTS word_aliases (
    alias_word VARCHAR(50) PRIMARY KEY,          -- 例如：冰箱、雪柜、電冰箱
    word_id INTEGER NOT NULL REFERENCES words(word_id) ON DELETE CASCADE
);

-- 3. 謎題關卡（每日一題）
CREATE TABLE IF NOT EXISTS puzzles (
    puzzle_id INTEGER PRIMARY KEY,
    puzzle_date DATE UNIQUE NOT NULL,            -- 2026-12-01
    target_word_id INTEGER NOT NULL REFERENCES words(word_id),
    hint_text TEXT                               -- 預先生成廣東話提示
);

-- 4. 預計算每日排名（熱表：O(1) 查詢）
CREATE TABLE IF NOT EXISTS puzzle_rankings (
    puzzle_id INTEGER NOT NULL REFERENCES puzzles(puzzle_id) ON DELETE CASCADE,
    word_id INTEGER NOT NULL REFERENCES words(word_id) ON DELETE CASCADE,
    rank INTEGER NOT NULL,                       -- 1 = 謎底
    similarity_score REAL NOT NULL,              -- cosine 0~1
    display_percent REAL,                        -- 非線性映射後給前端的熱度 0~100
    PRIMARY KEY (puzzle_id, word_id)
);

-- 5. 稀疏港式俚語／文化聯想邊（唔用全域 culture 權重）
-- 計分：final = max(semantic_mapped, culture_edge)；大多數 pair 無邊 → 不影響
CREATE TABLE IF NOT EXISTS culture_links (
    from_word VARCHAR(50) NOT NULL,              -- 例如：波
    to_word VARCHAR(50) NOT NULL,                -- 例如：乳房
    score REAL NOT NULL CHECK (score >= 0 AND score <= 1),  -- 0.95+ = 極高聯想
    tag VARCHAR(40) DEFAULT 'cantonese_slang',   -- cantonese_slang / hk_culture / …
    bidirectional INTEGER NOT NULL DEFAULT 1,    -- 1 = 雙向；0 = 只 from→to
    note TEXT,
    PRIMARY KEY (from_word, to_word)
);

CREATE INDEX IF NOT EXISTS idx_puzzle_rank ON puzzle_rankings(puzzle_id, rank);
CREATE INDEX IF NOT EXISTS idx_words_candidate ON words(is_target_candidate);
CREATE INDEX IF NOT EXISTS idx_alias_word_id ON word_aliases(word_id);
CREATE INDEX IF NOT EXISTS idx_culture_to ON culture_links(to_word);
CREATE INDEX IF NOT EXISTS idx_culture_from ON culture_links(from_word);
