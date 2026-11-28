/**
 * 隱藏詞語（廣東話）— 共用：正規化、相似度、Firebase helpers
 * 自由輸入提示；分數優先用自訂 API，其次瀏覽器 embedding，最後字面 fallback。
 */
(function (global) {
  const HW = {
    FB_ROOT: 'hiddenWords',
    TARGET_PERCENT: 95,
    MAX_HINTS: 10,
    embedder: null,
    embedCache: new Map(),
    scoreMode: 'fallback', // api | embed | fallback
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
    return calibratePercent(cosine(va, vb));
  }

  /**
   * @returns {{ percent: number, mode: string }}
   */
  async function scoreSimilarity(hint, target, opts = {}) {
    const na = normalizeText(hint);
    const nb = normalizeText(target);
    if (!na || !nb) return { percent: 0, mode: 'empty' };
    if (na === nb) return { percent: 100, mode: 'exact' };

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
        const percent = await scoreViaEmbed(hint, target, opts.onProgress);
        HW.scoreMode = 'embed';
        return { percent, mode: 'embed' };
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
    ensureEmbedder,
    scoreSimilarity,
    lexicalPercent,
    roomRef,
    publicStateFromSnap,
  };
})(typeof window !== 'undefined' ? window : globalThis);
