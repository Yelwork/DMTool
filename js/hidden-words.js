/**
 * 隱藏詞語（廣東話）— 共用：正規化、同義詞解析、預計算排名查詢、相似度、Firebase helpers
 *
 * 查分優先序：
 *  1) 預計算 puzzle rankings（aliases → word_id → O(1) 排名）
 *  2) 自訂 Score API
 *  3) 瀏覽器 embedding
 *  4) 字面 fallback
 * 詞庫外（OOV）：embedding vs 謎底 → 二分搜尋近似排名
 */
(function (global) {
  const HW = {
    FB_ROOT: 'hiddenWords',
    TARGET_PERCENT: 95,
    MAX_HINTS: 10,
    embedder: null,
    embedCache: new Map(),
    scoreMode: 'fallback', // rankings | api | embed | fallback | oov
    puzzle: null, // loaded daily / room puzzle pack
  };

  function normalizeText(s) {
    return String(s || '')
      .normalize('NFKC')
      .replace(/[\u200b-\u200d\ufeff]/g, '')
      .replace(/\s+/g, '')
      .trim()
      .toLowerCase();
  }

  function roomCode(len = 4) {
    const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
    let out = '';
    for (let i = 0; i < len; i++) out += chars[Math.floor(Math.random() * chars.length)];
    return out;
  }

  function cosine(a, b) {
    let dot = 0, na = 0, nb = 0;
    const n = Math.min(a.length, b.length);
    for (let i = 0; i < n; i++) {
      dot += a[i] * b[i];
      na += a[i] * a[i];
      nb += b[i] * b[i];
    }
    if (!na || !nb) return 0;
    return dot / (Math.sqrt(na) * Math.sqrt(nb));
  }

  /** Map cosine ~[-1,1] (typical 0.1–0.9) to show-like 0–100 */
  function calibratePercent(cos) {
    const x = Math.max(0, Math.min(1, (cos - 0.12) / 0.78));
    return Math.round(100 * Math.pow(x, 0.9));
  }

  function bigrams(s) {
    const t = normalizeText(s);
    const set = new Set();
    if (t.length <= 1) {
      if (t) set.add(t);
      return set;
    }
    for (let i = 0; i < t.length - 1; i++) set.add(t.slice(i, i + 2));
    return set;
  }

  function lexicalPercent(a, b) {
    const na = normalizeText(a);
    const nb = normalizeText(b);
    if (!na || !nb) return 0;
    if (na === nb) return 100;
    if (na.includes(nb) || nb.includes(na)) {
      const ratio = Math.min(na.length, nb.length) / Math.max(na.length, nb.length);
      return Math.round(70 + 25 * ratio);
    }
    const A = bigrams(na);
    const B = bigrams(nb);
    let inter = 0;
    A.forEach((g) => { if (B.has(g)) inter++; });
    const union = A.size + B.size - inter || 1;
    const j = inter / union;
    return Math.round(100 * Math.pow(j, 0.65));
  }

  function getScoreApi() {
    return (localStorage.getItem('hw_score_api') || '').trim();
  }

  /**
   * 載入預計算謎題包（data/hidden-words/puzzles/*.json）
   * @returns {Promise<object|null>}
   */
  async function loadPuzzle(url) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error('puzzle ' + res.status);
    const data = await res.json();
    HW.puzzle = data;
    return data;
  }

  function setPuzzle(data) {
    HW.puzzle = data || null;
    return HW.puzzle;
  }

  /**
   * 標準化輸入：aliases → word_id；否則查 canonical。
   * @returns {{ wordId: number|null, canonical: string|null, input: string, display: string }|null}
   */
  function resolveWord(input, puzzle = HW.puzzle) {
    const raw = String(input || '').trim();
    const key = normalizeText(raw);
    if (!key || !puzzle) return null;

    const aliases = puzzle.aliases || {};
    // exact then case-folded keys（aliases 檔通常已是原文）
    let wordId = aliases[raw] ?? aliases[key];
    if (wordId == null) {
      // 掃一遍 NFKC 對照（詞庫不大時可接受）
      for (const [alias, wid] of Object.entries(aliases)) {
        if (normalizeText(alias) === key) {
          wordId = wid;
          break;
        }
      }
    }
    if (wordId == null) return null;

    const byId = puzzle.rankings_by_word_id || {};
    const entry = byId[String(wordId)];
    const canonical = entry?.canonical || null;
    const display =
      canonical && normalizeText(canonical) !== key
        ? `${raw}（${canonical}）`
        : raw || canonical;
    return { wordId: Number(wordId), canonical, input: raw, display };
  }

  /**
   * O(1) 查排名。同義詞（雪櫃／冰箱）同分同排名。
   */
  function lookupRanking(input, puzzle = HW.puzzle) {
    const resolved = resolveWord(input, puzzle);
    if (!resolved) return null;
    const entry = (puzzle.rankings_by_word_id || {})[String(resolved.wordId)];
    if (!entry) return null;
    return {
      ...resolved,
      rank: entry.rank,
      score: entry.score,
      percent: Math.round(entry.percent ?? calibratePercent(entry.score)),
      vocabSize: puzzle.vocab_size || Object.keys(puzzle.rankings_by_word_id || {}).length,
    };
  }

  /**
   * 依 similarity 分數在已排序分數陣列中二分，推算近似排名（OOV fallback）。
   * scoresDesc：由高到低的 similarity_score
   */
  function estimateRankFromScore(score, scoresDesc) {
    if (!scoresDesc || !scoresDesc.length) return null;
    let lo = 0;
    let hi = scoresDesc.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (scoresDesc[mid] >= score) lo = mid + 1;
      else hi = mid;
    }
    // lo = 第一個 < score 的位置 → rank = lo（1-based 時，若 score 等於第 0 則 rank 1）
    const rank = Math.max(1, Math.min(scoresDesc.length, lo + 1));
    return rank;
  }

  function scoresDescending(puzzle = HW.puzzle) {
    if (!puzzle) return null;
    if (puzzle._scoresDesc) return puzzle._scoresDesc;
    const rows = Object.values(puzzle.rankings_by_word_id || {});
    const scores = rows.map((r) => Number(r.score)).sort((a, b) => b - a);
    puzzle._scoresDesc = scores;
    return scores;
  }

  async function scoreViaApi(hint, target) {
    const url = getScoreApi();
    if (!url) return null;
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ hint, target, a: hint, b: target }),
    });
    if (!res.ok) throw new Error('score api ' + res.status);
    const data = await res.json();
    const p = Number(data.percent ?? data.score ?? data.similarity);
    if (!Number.isFinite(p)) throw new Error('score api missing percent');
    return Math.max(0, Math.min(100, Math.round(p <= 1 ? p * 100 : p)));
  }

  async function ensureEmbedder(onProgress) {
    if (HW.embedder) return HW.embedder;
    if (onProgress) onProgress('載入語意模型中（首次較慢）…');
    const { pipeline, env } = await import('https://cdn.jsdelivr.net/npm/@xenova/transformers@2.17.2');
    env.allowLocalModels = false;
    HW.embedder = await pipeline('feature-extraction', 'Xenova/paraphrase-multilingual-MiniLM-L12-v2', {
      progress_callback: (x) => {
        if (!onProgress || !x) return;
        if (x.status === 'progress' && x.total) {
          onProgress(`模型 ${Math.round((100 * x.loaded) / x.total)}%`);
        } else if (x.status) onProgress(String(x.status));
      },
    });
    return HW.embedder;
  }

  async function embed(text) {
    const key = normalizeText(text);
    if (HW.embedCache.has(key)) return HW.embedCache.get(key);
    const extractor = await ensureEmbedder();
    const out = await extractor(text, { pooling: 'mean', normalize: true });
    const arr = Array.from(out.data);
    HW.embedCache.set(key, arr);
    return arr;
  }

  async function scoreViaEmbed(hint, target, onProgress) {
    await ensureEmbedder(onProgress);
    const [va, vb] = await Promise.all([embed(hint), embed(target)]);
    return { percent: calibratePercent(cosine(va, vb)), cos: cosine(va, vb) };
  }

  /**
   * @returns {{
   *   percent: number,
   *   mode: string,
   *   rank?: number|null,
   *   display?: string,
   *   canonical?: string,
   *   score?: number,
   *   vocabSize?: number,
   *   oov?: boolean
   * }}
   */
  async function scoreSimilarity(hint, target, opts = {}) {
    const na = normalizeText(hint);
    const nb = normalizeText(target);
    if (!na || !nb) return { percent: 0, mode: 'empty' };
    if (na === nb) {
      return {
        percent: 100,
        mode: 'exact',
        rank: 1,
        display: hint,
        canonical: target,
        score: 1,
      };
    }

    const puzzle = opts.puzzle || HW.puzzle;
    // 僅當本局謎底＝預計算包的 target（或同 word_id）才用排名表
    const puzzleMatchesTarget = (() => {
      if (!puzzle?.target_word) return false;
      if (normalizeText(puzzle.target_word) === nb) return true;
      const t = resolveWord(target, puzzle);
      return !!(t && Number(t.wordId) === Number(puzzle.target_word_id));
    })();

    // 1) 預計算排名（含同義詞：雪櫃／冰箱同分同排名）
    if (puzzle && puzzleMatchesTarget && opts.preferRankings !== false) {
      const hit = lookupRanking(hint, puzzle);
      if (hit) {
        HW.scoreMode = 'rankings';
        return {
          percent: hit.percent,
          mode: 'rankings',
          rank: hit.rank,
          display: hit.display,
          canonical: hit.canonical,
          score: hit.score,
          vocabSize: hit.vocabSize,
          oov: false,
        };
      }

      // OOV：即時 embedding + 二分推算排名
      if (opts.allowOov !== false) {
        try {
          const emb = await scoreViaEmbed(hint, puzzle.target_word || target, opts.onProgress);
          const scores = scoresDescending(puzzle);
          const estRank = estimateRankFromScore(emb.cos, scores);
          HW.scoreMode = 'oov';
          return {
            percent: emb.percent,
            mode: 'oov',
            rank: estRank,
            display: hint,
            score: emb.cos,
            vocabSize: puzzle.vocab_size,
            oov: true,
          };
        } catch (e) {
          console.warn('HW OOV embed failed', e);
        }
      }
    }

    if (getScoreApi()) {
      try {
        const percent = await scoreViaApi(hint, target);
        if (percent != null) {
          HW.scoreMode = 'api';
          return { percent, mode: 'api' };
        }
      } catch (e) {
        console.warn('HW score API failed', e);
      }
    }

    if (opts.preferEmbed !== false) {
      try {
        const emb = await scoreViaEmbed(hint, target, opts.onProgress);
        HW.scoreMode = 'embed';
        return { percent: emb.percent, mode: 'embed', score: emb.cos };
      } catch (e) {
        console.warn('HW embed failed', e);
      }
    }

    HW.scoreMode = 'fallback';
    return { percent: lexicalPercent(hint, target), mode: 'fallback' };
  }

  function roomRef(db, code) {
    return db.ref(`${HW.FB_ROOT}/${String(code || '').toUpperCase()}`);
  }

  function publicStateFromSnap(val) {
    if (!val) return null;
    const hints = val.hints ? Object.keys(val.hints).sort().map((k) => ({ id: k, ...val.hints[k] })) : [];
    const guesses = val.guesses ? Object.keys(val.guesses).map((k) => ({ id: k, ...val.guesses[k] })) : [];
    guesses.sort((a, b) => (a.at || 0) - (b.at || 0));
    return {
      code: val.code || '',
      phase: val.phase || 'lobby',
      round: val.round || 1,
      hostName: val.hostName || 'DM',
      maxHints: val.maxHints || HW.MAX_HINTS,
      targetPercent: val.targetPercent || HW.TARGET_PERCENT,
      hintCount: hints.length,
      hints,
      guesses,
      revealWord: val.revealWord || null,
      winners: val.winners || [],
      updatedAt: val.updatedAt || 0,
      scoreMode: val.scoreMode || null,
      puzzleDate: val.puzzleDate || null,
      puzzleUrl: val.puzzleUrl || null,
    };
  }

  global.HiddenWords = {
    HW,
    normalizeText,
    roomCode,
    getScoreApi,
    setScoreApi(url) {
      localStorage.setItem('hw_score_api', String(url || '').trim());
    },
    loadPuzzle,
    setPuzzle,
    resolveWord,
    lookupRanking,
    estimateRankFromScore,
    ensureEmbedder,
    scoreSimilarity,
    lexicalPercent,
    roomRef,
    publicStateFromSnap,
  };
})(typeof window !== 'undefined' ? window : globalThis);
