/**
 * 隱藏詞語（廣東話）— 四層混合評分（words.hk 結構）
 *
 *  1) 圖譜層：culture／詞典交叉引用／粵拼同音／多義項 max-pool
 *  2) 雙語卡片向量：對 sense card（詞+yue+eng+例句）做 embedding，義項配對取 max
 *  3) 港式文化覆寫表（culture_links）
 *  4) 非線性 sigmoid 校準 → 1%–99%（完全相同 100；別名 99）
 *
 * 另：當日 puzzle rankings、Score API 仍可作加速／覆寫。
 */
(function (global) {
  const HW = {
    FB_ROOT: 'hiddenWords',
    DEFAULT_ROOM: 'HW1', // 全場共用一間預設房；玩家唔使揀房間
    TARGET_PERCENT: 95,
    MAX_HINTS: 10,
    MAX_STAGES: 3, // 每出題者最多 3 個提示階段
    BIG_ROUNDS: 2, // 兩大回合
    ENVELOPE_SIZE: 5, // 每人信封詞數
    HINT_SECONDS: 2 * 60, // 每階段提供詞時限（固定上限，送提示唔延長）
    HINT_EXTEND_SECONDS: 0, // 已停用：提示唔再疊加時間
    GUESS_SECONDS: 2 * 60, // 猜題時限
    START_PIECES: 3, // 開局皮斯
    MIN_PLAYERS: 2,
    RESOLVE_ACK_MS: 60 * 1000, // 最終結果：全員撳 OK 或最多等 1 分鐘（中間階段自動繼續）
    PRESENCE_TIMEOUT_MS: 2 * 60 * 1000, // 2 分鐘無心跳 → 自動踢出
    HEARTBEAT_MS: 15 * 1000, // 心跳間隔
    embedder: null,
    embedCache: new Map(),
    scoreMode: 'fallback',
    puzzle: null,
    culture: null, // { by_pair, edges }
    hybrid: null, // senses / jyutping / cross_refs
    neighbors: null, // Map target → Map hint → percent (Top-K offline)
    crossRef: null, // Map "a\\tb" → percent
    candidates: null,
    nounSet: null, // Set of allowed hint/target nouns
    lexicon: null, // Map canonical → { definition, pos, wordId }
    aliasToCanonical: null, // Map alias → canonical
    shortToFull: null, // Map 短稱 → 書面全稱（信封唔用短稱）
    hintVocab: null, // Set：提示可用真實詞（words.hk 1–4 字；擋假詞）
    brandLinks: null,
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

  /** 非完全相同／非別名時嘅軟頂（100 只畀 exact） */
  const SOFT_MAX_PERCENT = 99;
  /** 有效提示最低分：避免 embedding／釋義失手顯示 0% 好似壞咗 */
  const MIN_HINT_PERCENT = 5;

  /** 高分段用 0.5 一格：95 / 96 / 96.5 / 97 / 98 / 99 */
  function snapPercent(p) {
    const n = Number(p);
    if (!Number.isFinite(n) || n <= 0) return 0;
    if (n >= 100) return 100;
    const step = n >= 90 ? 0.5 : 1;
    const snapped = Math.round(n / step) * step;
    const clipped = Math.min(SOFT_MAX_PERCENT, Math.max(0, snapped));
    // 極細正數唔好 round 成 0（例如 0.4 → 1）
    if (n > 0 && clipped <= 0) return step >= 1 ? 1 : step;
    return Math.round(clipped * 10) / 10;
  }

  /** 計分結果封底：empty／假詞倒序除外，真實提示至少 MIN_HINT_PERCENT */
  function applyHintPercentFloor(result) {
    if (!result) return { percent: 0, mode: 'empty' };
    const mode = result.mode || '';
    if (mode === 'empty' || mode === 'anagram_reject' || mode === 'exact' || mode === 'alias') {
      return { ...result, percent: snapPercent(result.percent) };
    }
    const raw = Number(result.percent);
    const p = Number.isFinite(raw) ? raw : 0;
    if (p > 0 && p < MIN_HINT_PERCENT) {
      return { ...result, percent: MIN_HINT_PERCENT, floored: true, rawPercent: p };
    }
    if (!(p > 0)) {
      return {
        ...result,
        percent: MIN_HINT_PERCENT,
        floored: true,
        rawPercent: 0,
        mode: mode || 'baseline',
      };
    }
    return { ...result, percent: snapPercent(p) };
  }

  function formatPercent(p) {
    const n = snapPercent(p);
    if (!n && n !== 0) return '—';
    if (Math.abs(n - Math.round(n)) < 0.05) return String(Math.round(n));
    return n.toFixed(1);
  }

  /**
   * Layer 4：非線性 S 曲線 → 1%–99%（高段 0.5 格）
   * bonus：近音粵拼等向量加權（例如 +0.15）
   */
  function calibratePercent(cos, bonus = 0) {
    const raw = Math.max(0, Math.min(1, (Number(cos) || 0) + (Number(bonus) || 0)));
    // 無表語意路徑：中心下移，中高 cosine 更容易接近停關門檻
    const k = 11;
    const center = 0.38;
    const sigmoid = 1 / (1 + Math.exp(-k * (raw - center)));
    return snapPercent(Math.min(SOFT_MAX_PERCENT, Math.max(1, sigmoid * SOFT_MAX_PERCENT)));
  }

  /**
   * 無 culture／neighbor／cross_ref 時，釋義／字面／embedding 再抬高關鍵度。
   * 低分噪音少動；中高段拉開 95–99，唔好全部頂死 99。
   */
  function boostSemanticPercent(percent) {
    const p = Number(percent) || 0;
    if (p <= 0) return 0;
    if (p < 20) return snapPercent(p);
    // 90–100 映射到 94–99，保留 95 / 96 / 96.5 / 97 / 98 / 99
    if (p >= 90) {
      const t = Math.min(1, (p - 90) / 10);
      return snapPercent(94 + t * 5);
    }
    const stretched = 100 * Math.pow(Math.min(1, p / 100), 0.62);
    const mixed = 0.40 * p + 0.60 * stretched;
    const extra = 4;
    return snapPercent(Math.min(93.5, Math.max(p, mixed + extra)));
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

  /** 最長連續共用字串（處理 洗衣機↔洗衣店／洗衣服） */
  function longestCommonSubstring(a, b) {
    const s = normalizeText(a);
    const t = normalizeText(b);
    if (!s || !t) return "";
    let best = "";
    for (let i = 0; i < s.length; i++) {
      for (let j = 0; j < t.length; j++) {
        let k = 0;
        while (i + k < s.length && j + k < t.length && s[i + k] === t[j + k]) k++;
        if (k > best.length) best = s.slice(i, i + k);
      }
    }
    return best;
  }

  function compoundOverlapPercent(a, b) {
    const na = normalizeText(a);
    const nb = normalizeText(b);
    if (!na || !nb) return 0;
    if (na === nb) return 100;
    if (na.includes(nb) || nb.includes(na)) {
      const ratio = Math.min(na.length, nb.length) / Math.max(na.length, nb.length);
      return Math.round(85 + 15 * ratio);
    }
    const shared = longestCommonSubstring(na, nb);
    // 二字／三字詞共用一字都好關鍵（型格↔風格 共用「格」）
    if (shared.length === 1 && na.length >= 2 && nb.length >= 2 && na.length <= 3 && nb.length <= 3) {
      return Math.min(92, Math.round(80 + (2 / Math.max(na.length, nb.length)) * 10));
    }
    if (shared.length < 2) return 0;
    // 共用「洗衣」(2字) vs 三字詞 → 約 90%+
    const cover = shared.length / Math.max(na.length, nb.length);
    const shortCover = shared.length / Math.min(na.length, nb.length);
    const score = 0.55 * cover + 0.45 * shortCover;
    if (shared.length >= 2 && shortCover >= 0.66) {
      return Math.min(99, Math.round(88 + score * 12));
    }
    if (shared.length >= 2) {
      return Math.min(94, Math.round(70 + score * 30));
    }
    return 0;
  }

  function lexicalPercent(a, b) {
    const na = normalizeText(a);
    const nb = normalizeText(b);
    if (!na || !nb) return 0;
    if (na === nb) return 100;
    const compound = compoundOverlapPercent(na, nb);
    if (na.includes(nb) || nb.includes(na)) {
      const ratio = Math.min(na.length, nb.length) / Math.max(na.length, nb.length);
      return Math.max(compound, Math.round(70 + 25 * ratio));
    }
    const A = bigrams(na);
    const B = bigrams(nb);
    let inter = 0;
    A.forEach((g) => { if (B.has(g)) inter++; });
    const union = A.size + B.size - inter || 1;
    const j = inter / union;
    const bigramPct = Math.round(100 * Math.pow(j, 0.65));
    // 短詞單字重疊（型格／風格）
    let uniPct = 0;
    if (na.length <= 3 && nb.length <= 3) {
      const ca = new Set([...na]);
      const cb = new Set([...nb]);
      let share = 0;
      ca.forEach((ch) => { if (cb.has(ch)) share++; });
      if (share > 0) {
        uniPct = Math.round(100 * (share / Math.max(ca.size, cb.size)) * 0.88);
      }
    }
    return Math.max(compound, bigramPct, uniPct);
  }

  function featureGrams(text) {
    const t = normalizeText(text);
    const set = new Set();
    for (let i = 0; i < t.length; i++) {
      const ch = t[i];
      if (ch >= "\u4e00" && ch <= "\u9fff") set.add(ch);
      if (i + 1 < t.length) set.add(t.slice(i, i + 2));
    }
    return set;
  }

  function setCosine(a, b) {
    if (!a.size || !b.size) return 0;
    let inter = 0;
    a.forEach((g) => { if (b.has(g)) inter++; });
    return inter / Math.sqrt(a.size * b.size);
  }

  function defContainsWord(definition, word) {
    const d = normalizeText(definition);
    const w = normalizeText(word);
    if (!d || !w || w.length < 2) return false;
    return d.includes(w);
  }

  function mapDefCosine(c) {
    // 釋義特徵更易進入高相關帶
    if (c >= 0.36) return Math.min(100, Math.round(95 + ((c - 0.36) / 0.64) * 5));
    if (c >= 0.24) return Math.round(82 + ((c - 0.24) / 0.12) * 13);
    if (c >= 0.15) return Math.round(60 + ((c - 0.15) / 0.09) * 22);
    if (c >= 0.08) return Math.round(35 + ((c - 0.08) / 0.07) * 25);
    return Math.round(Math.max(0, c * 280));
  }

  function getSenses(word) {
    const w = canonicalize(word);
    const fromHybrid = HW.hybrid?.senses?.[w] || HW.hybrid?.senses?.[normalizeText(w)];
    if (fromHybrid && fromHybrid.length) return fromHybrid;
    const def = HW.lexicon?.get(w)?.definition;
    if (def) {
      return [{
        yue: def,
        eng: '',
        eg: '',
        card: `${w} (${HW.lexicon.get(w)?.pos || '名詞'}): ${def}`,
      }];
    }
    return [{ yue: w, eng: '', eg: '', card: w }];
  }

  function sensePairPercent(ha, sa, hb, sb) {
    const da = sa?.yue || '';
    const db = sb?.yue || '';
    let best = 0;
    if (defContainsWord(db, ha)) best = Math.max(best, 95);
    if (defContainsWord(da, hb)) best = Math.max(best, 68);
    const hintVsTargetDef = db ? setCosine(featureGrams(ha), featureGrams(db)) : 0;
    const targetVsHintDef = da ? setCosine(featureGrams(hb), featureGrams(da)) : 0;
    best = Math.max(best, mapDefCosine(Math.max(hintVsTargetDef, targetVsHintDef)));
    const ga = featureGrams(ha + da + (sa?.eng || ''));
    const gb = featureGrams(hb + db + (sb?.eng || ''));
    best = Math.max(best, mapDefCosine(setCosine(ga, gb)));
    return best;
  }

  /**
   * Layer 1 多義項：所有義項配對取 max（冷門義項命中可打高分）
   */
  /** 職業／工作／行業／職位語意圈：釋義提到職業標記時抬高 */
  const JOB_HUB_WORDS = new Set(['職業', '工作', '行業', '職位']);
  const JOB_DEF_MARKERS =
    /職業|行業|職位|返工|打工|專業人士|專業人員|為職業|為業|一種職業|僱員|員工|上班族|打工仔|從事.{0,8}工作/;

  function jobHubPercent(hint, target) {
    const ha = canonicalize(hint);
    const hb = canonicalize(target);
    const hub = JOB_HUB_WORDS.has(hb) ? hb : (JOB_HUB_WORDS.has(ha) ? ha : null);
    if (!hub) return 0;
    const other = hub === hb ? ha : hb;
    if (!other || other === hub) return 0;
    if (JOB_HUB_WORDS.has(other)) {
      if ((hub === '職業' && other === '工作') || (hub === '工作' && other === '職業')) return 97;
      if ((hub === '職業' && other === '行業') || (hub === '行業' && other === '職業')) return 96;
      if ((hub === '職業' && other === '職位') || (hub === '職位' && other === '職業')) return 95;
      return 92;
    }
    const blob = getSenses(other)
      .map((s) => `${s.yue || ''} ${s.eng || ''} ${s.card || ''}`)
      .join(' ');
    if (JOB_DEF_MARKERS.test(normalizeText(blob))) return 92;
    return 0;
  }

  function definitionPercent(hint, target) {
    const ha = canonicalize(hint);
    const hb = canonicalize(target);
    const sensesA = getSenses(ha);
    const sensesB = getSenses(hb);
    let best = jobHubPercent(ha, hb);
    for (const sa of sensesA) {
      for (const sb of sensesB) {
        best = Math.max(best, sensePairPercent(ha, sa, hb, sb));
      }
    }
    return best;
  }

  function lookupCrossRef(a, b) {
    if (!HW.crossRef) return null;
    const na = normalizeText(canonicalize(a));
    const nb = normalizeText(canonicalize(b));
    if (!na || !nb) return null;
    return HW.crossRef.get(na + '\t' + nb)
      || HW.crossRef.get(canonicalize(a) + '\t' + canonicalize(b))
      || null;
  }

  function toneStripJp(jp) {
    return String(jp || '').replace(/[1-6]/g, '');
  }

  /** Layer 1 粵拼：全同音保底；近音（聲韻同、調不同）回傳 cos bonus */
  function jyutpingSignal(hint, target) {
    const jpMap = HW.hybrid?.jyutping;
    if (!jpMap) return null;
    const ha = canonicalize(hint);
    const hb = canonicalize(target);
    const pa = jpMap[ha] || jpMap[normalizeText(ha)];
    const pb = jpMap[hb] || jpMap[normalizeText(hb)];
    if (!pa || !pb) return null;
    if (pa === pb) {
      return { percent: 92, mode: 'jyutping_exact', bonus: 0, jp: pa };
    }
    if (toneStripJp(pa) === toneStripJp(pb)) {
      return { percent: 0, mode: 'jyutping_near', bonus: 0.15, jp: pa + '~' + pb };
    }
    return null;
  }

  async function loadHybridIndex(url) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error('hybrid_index ' + res.status);
    const data = await res.json();
    HW.hybrid = data;
    const map = new Map();
    (data.cross_refs || []).forEach((e) => {
      const pct = snapPercent(Number(e.percent) || 96);
      map.set(`${e.a}\t${e.b}`, pct);
      map.set(`${e.b}\t${e.a}`, pct);
      map.set(`${normalizeText(e.a)}\t${normalizeText(e.b)}`, pct);
      map.set(`${normalizeText(e.b)}\t${normalizeText(e.a)}`, pct);
    });
    HW.crossRef = map;
    return data;
  }

  /** 離線 Top-K 鄰居表（build_neighbor_index.py）→ O(1) 查 percent */
  async function loadNeighborIndex(url) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error('neighbor_index ' + res.status);
    const data = await res.json();
    const outer = new Map();
    const top = data.top || {};
    Object.keys(top).forEach((target) => {
      const inner = new Map();
      (top[target] || []).forEach((pair) => {
        const hint = pair[0];
        const pct = Math.round(Number(pair[1]) || 0);
        if (hint && pct > 0) {
          inner.set(hint, pct);
          inner.set(normalizeText(hint), pct);
        }
      });
      outer.set(target, inner);
      outer.set(normalizeText(target), inner);
    });
    HW.neighbors = outer;
    return data;
  }

  function lookupNeighborPercent(hint, target) {
    if (!HW.neighbors) return null;
    const hb = canonicalize(target);
    const ha = canonicalize(hint);
    const hintKeys = [ha, normalizeText(ha), normalizeText(hint), hint].filter(Boolean);
    const targetKeys = [hb, normalizeText(hb), normalizeText(target), target].filter(Boolean);
    let best = null;
    const pick = (outerKey, innerKeys) => {
      const inner = HW.neighbors.get(outerKey) || HW.neighbors.get(normalizeText(outerKey));
      if (!inner) return;
      for (let i = 0; i < innerKeys.length; i++) {
        const pct = inner.get(innerKeys[i]);
        if (pct == null) continue;
        const n = Number(pct) || 0;
        if (best == null || n > best) best = n;
      }
    };
    // 雙向取 max：新聞→報紙 可能 83，報紙→新聞 93 → 用 93
    for (let i = 0; i < targetKeys.length; i++) pick(targetKeys[i], hintKeys);
    for (let i = 0; i < hintKeys.length; i++) pick(hintKeys[i], targetKeys);
    return best == null ? null : snapPercent(Math.min(SOFT_MAX_PERCENT, Math.max(1, best)));
  }

  function canonicalize(word) {
    const raw = String(word || "").trim();
    const key = normalizeText(raw);
    if (!key) return raw;
    if (HW.aliasToCanonical?.has(key)) return HW.aliasToCanonical.get(key);
    if (HW.aliasToCanonical?.has(raw)) return HW.aliasToCanonical.get(raw);
    if (HW.lexicon?.has(raw)) return raw;
    if (HW.lexicon?.has(key)) return key;
    // puzzle aliases
    const resolved = resolveWord(raw, HW.puzzle);
    if (resolved?.canonical) return resolved.canonical;
    return raw;
  }

  function isAliasOf(hint, target) {
    const a = normalizeText(canonicalize(hint));
    const b = normalizeText(canonicalize(target));
    return !!(a && b && a === b);
  }

  async function loadLexicon(wordsUrl, aliasesUrl) {
    const res = await fetch(wordsUrl, { cache: "no-cache" });
    if (!res.ok) throw new Error("lexicon " + res.status);
    const text = await res.text();
    const map = new Map();
    const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/);
    const header = lines.shift() || "";
    const cols = header.split(",");
    const iWord = cols.indexOf("canonical_word");
    const iDef = cols.indexOf("definition");
    const iPos = cols.indexOf("pos");
    const iId = cols.indexOf("word_id");
    for (const line of lines) {
      if (!line.trim()) continue;
      // CSV 可能有引號；簡單 split 足夠（定義內少逗號；有則用 regex）
      const row = parseCsvLine(line);
      const word = (row[iWord] || "").trim();
      if (!word) continue;
      map.set(word, {
        wordId: Number(row[iId]) || 0,
        definition: (row[iDef] || "").trim(),
        pos: (row[iPos] || "").trim(),
      });
    }
    HW.lexicon = map;

    const aliasMap = new Map();
    // 自身
    map.forEach((_, w) => aliasMap.set(normalizeText(w), w));
    if (aliasesUrl) {
      try {
        const ares = await fetch(aliasesUrl, { cache: "no-cache" });
        if (ares.ok) {
          const atxt = await ares.text();
          const alines = atxt.replace(/^\uFEFF/, "").split(/\r?\n/);
          alines.shift();
          const idToWord = new Map();
          map.forEach((v, w) => idToWord.set(String(v.wordId), w));
          for (const line of alines) {
            if (!line.trim()) continue;
            const row = parseCsvLine(line);
            const alias = (row[0] || "").trim();
            const wid = String(row[1] || "").trim();
            const canon = idToWord.get(wid);
            if (alias && canon) {
              aliasMap.set(normalizeText(alias), canon);
              aliasMap.set(alias, canon);
            }
          }
        }
      } catch (_) {
        /* ignore */
      }
    }
    HW.aliasToCanonical = aliasMap;
    rebuildNounSet();
    return map;
  }

  function parseCsvLine(line) {
    const out = [];
    let cur = "";
    let q = false;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (ch === '"') {
        if (q && line[i + 1] === '"') {
          cur += '"';
          i++;
        } else q = !q;
        continue;
      }
      if (ch === "," && !q) {
        out.push(cur);
        cur = "";
        continue;
      }
      cur += ch;
    }
    out.push(cur);
    return out;
  }

  function getScoreApi() {
    try {
      if (typeof localStorage === 'undefined') return '';
      return (localStorage.getItem('hw_score_api') || '').trim();
    } catch (_) {
      return '';
    }
  }

  async function loadPuzzle(url) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error('puzzle ' + res.status);
    const data = await res.json();
    HW.puzzle = data;
    rebuildNounSet();
    return data;
  }

  function setPuzzle(data) {
    HW.puzzle = data || null;
    rebuildNounSet();
    return HW.puzzle;
  }

  /**
   * 載入稀疏俚語／文化聯想邊
   */
  async function loadCultureLinks(url) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error('culture_links ' + res.status);
    const data = await res.json();
    return setCultureLinks(data);
  }

  function setCultureLinks(data) {
    if (!data) {
      HW.culture = null;
      return null;
    }
    // 額外建 normalize key 索引，容許輕微字形差異
    const byNorm = new Map();
    const pairs = data.by_pair || {};
    Object.keys(pairs).forEach((k) => {
      const e = pairs[k];
      const a = normalizeText(e.from || k.split('\t')[0]);
      const b = normalizeText(e.to || k.split('\t')[1]);
      if (!a || !b) return;
      const key = a + '\t' + b;
      const prev = byNorm.get(key);
      if (!prev || Number(e.score) > Number(prev.score)) byNorm.set(key, e);
    });
    (data.edges || []).forEach((e) => {
      const a = normalizeText(e.from);
      const b = normalizeText(e.to);
      if (!a || !b) return;
      const score = Number(e.score);
      const put = (x, y) => {
        const key = x + '\t' + y;
        const prev = byNorm.get(key);
        if (!prev || score > Number(prev.score)) {
          byNorm.set(key, { ...e, from: e.from, to: e.to, score });
        }
      };
      put(a, b);
      if (e.bidirectional !== false && e.bidirectional !== 0) put(b, a);
    });
    HW.culture = { raw: data, byNorm };
    return HW.culture;
  }

  /**
   * 品牌 → 品類聯想（惠康↔超級市場、匯豐↔銀行…）
   * 合併入 culture 索引，令提示詞↔隱藏詞品牌關係可達 ≥92–96%。
   */
  async function loadBrandLinks(url) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error('brand_links ' + res.status);
    const data = await res.json();
    return mergeBrandLinks(data);
  }

  function mergeBrandLinks(data) {
    if (!data?.brands) return HW.culture;
    if (!HW.culture?.byNorm) {
      HW.culture = { raw: { edges: [], by_pair: {}, brands: data.brands }, byNorm: new Map() };
    }
    const byNorm = HW.culture.byNorm;
    const put = (from, to, percent, brand) => {
      const a = normalizeText(from);
      const b = normalizeText(to);
      if (!a || !b || a === b) return;
      const score = Math.max(0, Math.min(1, Number(percent) / 100));
      const edge = {
        from,
        to,
        score,
        percent: Number(percent),
        tag: 'hk_brand',
        bidirectional: true,
        note: `品牌：${brand}↔${to === brand ? from : to}`,
      };
      const key = a + '\t' + b;
      const prev = byNorm.get(key);
      if (!prev || score > Number(prev.score)) byNorm.set(key, edge);
    };
    Object.keys(data.brands).forEach((brand) => {
      const info = data.brands[brand] || {};
      const pct = Number(info.percent) || 95;
      (info.categories || []).forEach((cat) => {
        if (!cat) return;
        put(brand, cat, pct, brand);
        put(cat, brand, pct, brand);
      });
    });
    HW.culture.raw = { ...(HW.culture.raw || {}), brands: data.brands };
    HW.brandLinks = data;
    return HW.culture;
  }

  /**
   * 查稀疏 culture 邊（雙向已展開）。無邊 → null（唔抬權重）。
   */
  function lookupCultureEdge(a, b, culture = HW.culture) {
    if (!culture?.byNorm) return null;
    const na = normalizeText(a);
    const nb = normalizeText(b);
    if (!na || !nb || na === nb) return null;
    const e = culture.byNorm.get(na + '\t' + nb);
    if (!e) return null;
    const score = Number(e.score);
    const percent = Math.round(
      Number.isFinite(e.percent) ? e.percent : score <= 1 ? score * 100 : score
    );
    return {
      score,
      percent: Math.max(0, Math.min(100, percent)),
      tag: e.tag || 'cantonese_slang',
      note: e.note || '',
      from: e.from,
      to: e.to,
    };
  }

  function resolveWord(input, puzzle = HW.puzzle) {
    const raw = String(input || '').trim();
    const key = normalizeText(raw);
    if (!key || !puzzle) return null;

    const aliases = puzzle.aliases || {};
    let wordId = aliases[raw] ?? aliases[key];
    if (wordId == null) {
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

  function lookupRanking(input, puzzle = HW.puzzle) {
    const resolved = resolveWord(input, puzzle);
    if (!resolved) return null;
    const entry = (puzzle.rankings_by_word_id || {})[String(resolved.wordId)];
    if (!entry) return null;
    return {
      ...resolved,
      rank: entry.rank,
      score: entry.score,
      percent: snapPercent(entry.percent ?? calibratePercent(entry.score)),
      vocabSize: puzzle.vocab_size || Object.keys(puzzle.rankings_by_word_id || {}).length,
    };
  }

  function estimateRankFromScore(score, scoresDesc) {
    if (!scoresDesc || !scoresDesc.length) return null;
    let lo = 0;
    let hi = scoresDesc.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (scoresDesc[mid] >= score) lo = mid + 1;
      else hi = mid;
    }
    return Math.max(1, Math.min(scoresDesc.length, lo + 1));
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

  async function scoreViaEmbed(hint, target, onProgress, opts = {}) {
    await ensureEmbedder(onProgress);
    // Layer 2：詞典卡片向量 — 義項 card 兩兩配對取 max cosine
    const hCards = getSenses(hint).map((s) => s.card || s.yue || hint).slice(0, 4);
    const tCards = getSenses(target).map((s) => s.card || s.yue || target).slice(0, 4);
    const uniq = [...new Set([...hCards, ...tCards, hint, canonicalize(target) || target])];
    const vectors = {};
    for (const text of uniq) {
      vectors[text] = await embed(text);
    }
    let bestCos = -1;
    for (const hc of hCards) {
      for (const tc of tCards) {
        const c = cosine(vectors[hc], vectors[tc]);
        if (c > bestCos) bestCos = c;
      }
    }
    if (bestCos < 0) {
      bestCos = cosine(vectors[hint], vectors[canonicalize(target) || target]);
    }
    const bonus = Number(opts.jyutpingBonus) || 0;
    return {
      percent: calibratePercent(bestCos, bonus),
      cos: bestCos,
      bonus,
    };
  }

  /**
   * 將 base 結果同 culture 邊取 max（稀疏；無邊＝唔改）。
   */
  function applyCultureMax(base, hint, target) {
    const edge = lookupCultureEdge(hint, target);
    if (!edge) return base;
    if (edge.percent <= (base.percent || 0)) {
      return { ...base, culture: edge, cultureApplied: false };
    }
    const puzzle = HW.puzzle;
    let rank = base.rank != null ? base.rank : null;
    if (puzzle) {
      const est = estimateRankFromScore(edge.score, scoresDescending(puzzle));
      if (est != null) rank = est;
    }
    return {
      percent: edge.percent,
      mode: 'culture',
      rank,
      display: base.display || hint,
      canonical: base.canonical,
      score: edge.score,
      vocabSize: base.vocabSize,
      oov: base.oov,
      culture: edge,
      cultureApplied: true,
      basePercent: base.percent,
      baseMode: base.mode,
    };
  }

  async function scoreSimilarity(hint, target, opts = {}) {
    const na = normalizeText(hint);
    const nb = normalizeText(target);
    if (!na || !nb) return { percent: 0, mode: 'empty' };
    if (na === nb || isAliasOf(hint, target)) {
      const canon = canonicalize(target);
      return {
        percent: na === nb ? 100 : 99,
        mode: na === nb ? 'exact' : 'alias',
        rank: 1,
        display: na === nb ? hint : `${hint}（${canon}）`,
        canonical: canon,
        score: 1,
      };
    }

    // 假詞倒序／字序調轉（感覺→覺感）：唔當高相關；真詞對真詞（王國↔國王）照常計
    if (isCharAnagram(na, nb) && !isKnownHintWord(hint)) {
      return {
        percent: 3,
        mode: 'anagram_reject',
        display: hint,
        canonical: canonicalize(target),
        score: 0.03,
      };
    }

    const puzzle = opts.puzzle || HW.puzzle;
    const puzzleMatchesTarget = (() => {
      if (!puzzle?.target_word) return false;
      if (normalizeText(puzzle.target_word) === nb) return true;
      if (normalizeText(canonicalize(target)) === normalizeText(puzzle.target_word)) return true;
      const t = resolveWord(target, puzzle);
      return !!(t && Number(t.wordId) === Number(puzzle.target_word_id));
    })();

    let base = null;
    const take = (cand) => {
      if (!cand) return;
      const next = { ...cand, percent: snapPercent(cand.percent) };
      if (!base || (next.percent || 0) > (base.percent || 0)) base = next;
    };

    // Layer 3 / 既有：culture 強覆寫（可提早封頂）
    if (opts.preferCulture !== false) {
      const edge = lookupCultureEdge(hint, target)
        || lookupCultureEdge(canonicalize(hint), canonicalize(target));
      if (edge && edge.percent >= 95) {
        return applyHintPercentFloor({
          percent: Math.min(SOFT_MAX_PERCENT, edge.percent),
          mode: 'culture',
          display: hint,
          canonical: canonicalize(target),
          score: edge.score,
          culture: edge,
          cultureApplied: true,
        });
      }
      if (edge) {
        take({
          percent: edge.percent,
          mode: 'culture',
          display: hint,
          canonical: canonicalize(target),
          score: edge.score,
          culture: edge,
          cultureApplied: true,
        });
      }
    }

    // O(1) 離線鄰居表（hybrid 預計算 Top-K）
    {
      const np = lookupNeighborPercent(hint, target);
      if (np != null) {
        take({
          percent: np,
          mode: 'neighbor',
          display: hint,
          canonical: canonicalize(target),
          score: np / 100,
        });
      }
    }

    // Layer 1：詞典交叉引用
    const xref = lookupCrossRef(hint, target);
    if (xref != null) {
      take({
        percent: snapPercent(Math.min(SOFT_MAX_PERCENT, Math.max(95, Number(xref) || 96))),
        mode: 'cross_ref',
        display: hint,
        canonical: canonicalize(target),
        score: (Number(xref) || 96) / 100,
      });
    }

    // Layer 1：粵拼同音
    const jpSig = jyutpingSignal(hint, target);
    if (jpSig?.mode === 'jyutping_exact') {
      take({
        percent: jpSig.percent,
        mode: jpSig.mode,
        display: hint,
        canonical: canonicalize(target),
        score: jpSig.percent / 100,
        jyutping: jpSig.jp,
      });
    }

    // 預計算排名（當日 puzzle）
    if (puzzle && puzzleMatchesTarget && opts.preferRankings !== false) {
      const hit = lookupRanking(hint, puzzle);
      if (hit) {
        take({
          percent: hit.percent,
          mode: 'rankings',
          rank: hit.rank,
          display: hit.display,
          canonical: hit.canonical,
          score: hit.score,
          vocabSize: hit.vocabSize,
          oov: false,
        });
      }
    }

    // Score API
    if (getScoreApi()) {
      try {
        const percent = await scoreViaApi(hint, target);
        if (percent != null) take({ percent, mode: 'api', display: hint });
      } catch (e) {
        console.warn('HW score API failed', e);
      }
    }

    // Layer 1：多義項釋義 max-pool + 字面（無表路徑再 boost）
    {
      const defPct = definitionPercent(hint, target);
      const lexPct = lexicalPercent(hint, target);
      const localRaw = Math.max(defPct, lexPct);
      const localPct = boostSemanticPercent(localRaw);
      take({
        percent: localPct,
        mode: defPct >= lexPct ? 'definition' : 'fallback',
        display: hint,
        canonical: canonicalize(target),
        score: localPct / 100,
        rawPercent: localRaw,
        semanticBoost: localPct - localRaw,
      });
    }

    // Layer 2：雙語卡片 embedding（+ 近音 bonus；無表路徑再 boost）
    const wantEmbed = opts.preferEmbed !== false && opts.allowEmbed !== false;
    if (wantEmbed) {
      try {
        const emb = await scoreViaEmbed(
          hint,
          canonicalize(target) || target,
          opts.onProgress,
          { jyutpingBonus: jpSig?.mode === 'jyutping_near' ? jpSig.bonus : 0 },
        );
        const embBoosted = boostSemanticPercent(emb.percent);
        take({
          percent: embBoosted,
          mode: jpSig?.mode === 'jyutping_near' ? 'embed_jyutping' : 'embed',
          score: emb.cos,
          display: hint,
          jyutpingBonus: emb.bonus,
          rawPercent: emb.percent,
          semanticBoost: embBoosted - emb.percent,
        });
      } catch (e) {
        console.warn('HW embed failed', e);
      }
    }

    if (!base) {
      const raw = lexicalPercent(hint, target);
      base = { percent: boostSemanticPercent(raw), mode: 'fallback', rawPercent: raw };
    }

    // 再走一次 culture max（低於 95 嘅邊）
    if (opts.preferCulture !== false) {
      let best = applyCultureMax(base, hint, target);
      const c2 = applyCultureMax(best, canonicalize(hint), canonicalize(target));
      if ((c2.percent || 0) >= (best.percent || 0)) best = c2;
      HW.scoreMode = best.mode;
      return applyHintPercentFloor(best);
    }

    HW.scoreMode = base.mode;
    return applyHintPercentFloor(base);
  }

  function roomRef(db, code) {
    // 公開局況；隱藏詞／信封在 vault，唔掛喺呢度
    return db.ref(`${HW.FB_ROOT}/${String(code || '').toUpperCase()}/public`);
  }

  function vaultRef(db, code, uid) {
    return db.ref(
      `${HW.FB_ROOT}/${String(code || '').toUpperCase()}/vault/${String(uid || '')}`
    );
  }

  function loadLocalRtdbScript() {
    return new Promise((resolve, reject) => {
      if (typeof global.DmtoolLocalRtdb?.install === 'function') {
        resolve();
        return;
      }
      const existing = typeof document !== 'undefined'
        && document.querySelector('script[data-dmtool-local-rtdb]');
      if (existing) {
        existing.addEventListener('load', () => resolve());
        existing.addEventListener('error', () => reject(new Error('local-rtdb load failed')));
        return;
      }
      if (typeof document === 'undefined') {
        reject(new Error('local-rtdb unavailable'));
        return;
      }
      const s = document.createElement('script');
      s.src = './js/local-rtdb.js?v=20261129-hw24';
      s.async = true;
      s.dataset.dmtoolLocalRtdb = '1';
      s.onload = () => resolve();
      s.onerror = () => reject(new Error('local-rtdb load failed'));
      document.head.appendChild(s);
    });
  }

  function withTimeout(promise, ms, label) {
    let timer;
    return Promise.race([
      Promise.resolve(promise).finally(() => clearTimeout(timer)),
      new Promise((_, reject) => {
        timer = setTimeout(
          () => reject(new Error((label || 'timeout') + ' after ' + ms + 'ms')),
          ms,
        );
      }),
    ]);
  }

  function hasCloudFirebase() {
    return (
      typeof firebase !== 'undefined' &&
      !!firebase.database &&
      !!firebase.auth &&
      !global.__DMTOOL_LOCAL_RTDB__
    );
  }

  /** 雲端 RTDB 可用但匿名登入失敗時：用分頁 guest uid，唔轉本機房（跨裝置先睇到對方） */
  function makeGuestCloudUser(reason) {
    const KEY = 'dmtool_guest_uid';
    let uid = null;
    try {
      uid = sessionStorage.getItem(KEY);
      if (!uid) {
        uid = 'g_' + Math.random().toString(36).slice(2, 12);
        sessionStorage.setItem(KEY, uid);
      }
    } catch (_) {
      uid = 'g_' + Math.random().toString(36).slice(2, 12);
    }
    return {
      uid,
      isAnonymous: true,
      __guestCloud: true,
      __fallbackReason: reason || 'guest',
    };
  }

  /**
   * 匿名登入；失敗時：
   *  1) 雲端 SDK 仍在 → guest 雲端房（跨裝置同步）
   *  2) SDK 都無 → 本機 localStorage（只限此裝置）
   */
  async function ensureFirebaseAuth() {
    async function tryCloud() {
      if (typeof firebase === 'undefined' || !firebase.auth) {
        throw new Error('Firebase Auth 未載入');
      }
      // 已係本機 shim
      if (global.__DMTOOL_LOCAL_RTDB__) {
        const auth = firebase.auth();
        if (auth.currentUser) return auth.currentUser;
        const cred = await auth.signInAnonymously();
        return cred.user;
      }
      const auth = firebase.auth();
      if (auth.currentUser) return auth.currentUser;
      const cred = await auth.signInAnonymously();
      return cred.user;
    }
    try {
      // configuration-not-found 有時會 hang；唔好無限等
      return await withTimeout(tryCloud(), 5000, 'Firebase Auth');
    } catch (err) {
      const reason = (err && err.message) || String(err);
      // 關鍵：唔好用本機 shim 覆蓋已載入嘅雲端 firebase，否則大家都入「本機房」睇唔到對方
      if (hasCloudFirebase()) {
        return makeGuestCloudUser(reason);
      }
      await loadLocalRtdbScript();
      if (typeof global.DmtoolLocalRtdb?.install !== 'function') throw err;
      global.DmtoolLocalRtdb.install(global);
      const user = await tryCloud();
      user.__localFallback = true;
      user.__fallbackReason = reason;
      return user;
    }
  }

  /** Firebase RTDB 會把 JS array 存成 {0:…,1:…}；讀返要還原 */
  function asArray(val) {
    if (val == null) return [];
    if (Array.isArray(val)) return val.slice();
    if (typeof val === 'object') {
      return Object.keys(val)
        .filter((k) => /^\d+$/.test(k))
        .sort((a, b) => Number(a) - Number(b))
        .map((k) => val[k]);
    }
    return [];
  }

  function normalizeEnvelopes(raw) {
    const out = {};
    if (!raw || typeof raw !== 'object') return out;
    Object.keys(raw).forEach((pid) => {
      out[pid] = asArray(raw[pid]).map(String);
    });
    return out;
  }

  function publicStateFromSnap(val) {
    if (!val) return null;
    const hints = val.hints
      ? Object.keys(val.hints)
          .sort()
          .map((k) => ({ id: k, ...val.hints[k] }))
      : [];
    const guesses = val.guesses
      ? Object.keys(val.guesses).map((k) => ({ id: k, ...val.guesses[k] }))
      : [];
    guesses.sort((a, b) => (a.at || 0) - (b.at || 0));
    const players = [];
    if (val.players) {
      Object.keys(val.players).forEach((id) => {
        players.push({ id, ...val.players[id] });
      });
      players.sort((a, b) => (a.joinedAt || 0) - (b.joinedAt || 0));
    }
    const turnOrder = asArray(val.turnOrder).map(String);
    const turnIndex = Number(val.turnIndex) || 0;
    const guessMap = {};
    if (val.guessMap) {
      Object.keys(val.guessMap).forEach((id) => {
        const g = val.guessMap[id] || {};
        guessMap[id] = {
          id,
          ...g,
          texts: asArray(g.texts).map(String),
        };
      });
    }
    const winners = asArray(val.winners);
    const stageHistory = asArray(val.stageHistory).map((entry) => {
      const e = entry || {};
      const histHints = asArray(e.hints).map((h) => ({ ...(h || {}) }));
      const histGuesses = asArray(e.guesses).map((g) => ({
        ...(g || {}),
        texts: asArray((g || {}).texts).map(String),
      }));
      return {
        stage: Number(e.stage) || 1,
        hints: histHints,
        finalClue: e.finalClue || null,
        bestHintPercent: Number(e.bestHintPercent) || 0,
        guesses: histGuesses,
        winners: asArray(e.winners),
      };
    });
    return {
      code: val.code || '',
      phase: val.phase || 'lobby',
      bigRound: Number(val.bigRound) || 1,
      stage: Number(val.stage) || 1,
      hostId: val.hostId || null,
      hostName: val.hostName || '',
      maxHints: val.maxHints || HW.MAX_HINTS,
      maxStages: val.maxStages || HW.MAX_STAGES,
      targetPercent: val.targetPercent || HW.TARGET_PERCENT,
      hintSeconds: val.hintSeconds || HW.HINT_SECONDS,
      guessSeconds: val.guessSeconds || HW.GUESS_SECONDS,
      hintDeadline: val.hintDeadline || null,
      guessDeadline: val.guessDeadline || null,
      hintCount: hints.length,
      hints,
      stageHistory,
      guesses,
      guessMap,
      guessesRevealed: !!val.guessesRevealed,
      players,
      turnOrder,
      turnIndex,
      hinterId: turnOrder[turnIndex] || val.hinterId || null,
      bestHintPercent: Number(val.bestHintPercent) || 0,
      bestHintText: val.bestHintText || null,
      finalClue: val.finalClue || null,
      revealWord: val.revealWord || null,
      winners,
      scores: val.scores || {},
      pieces: val.pieces || {},
      // 信封／選詞／隱藏詞唔再經公開 snap 廣播
      envelopes: {},
      picks: {},
      pickReady: val.pickReady || {},
      pickRound: Number(val.pickRound) || 1,
      turnLog: asArray(val.turnLog),
      updatedAt: val.updatedAt || 0,
      scoreMode: val.scoreMode || null,
      _secretTarget: null,
    };
  }

  async function loadCandidates(url) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error('candidates ' + res.status);
    const data = await res.json();
    HW.candidates = data;
    // 候選 JSON 可內嵌 short_forms_removed；亦相容獨立 short_forms.json
    const embedded = data.short_forms_removed || data.short_to_full || null;
    if (embedded && typeof embedded === 'object') {
      const m = new Map();
      Object.keys(embedded).forEach((k) => {
        const full = embedded[k];
        if (k && full) m.set(normalizeText(k), String(full));
      });
      HW.shortToFull = m;
    }
    rebuildNounSet();
    return data;
  }

  async function loadShortForms(url) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error('short_forms ' + res.status);
    const data = await res.json();
    const raw = data.short_to_full || {};
    const m = HW.shortToFull ? new Map(HW.shortToFull) : new Map();
    Object.keys(raw).forEach((k) => {
      const full = raw[k];
      if (k && full) m.set(normalizeText(k), String(full));
    });
    HW.shortToFull = m;
    // 短稱只作 alias，唔入信封；canonical 指去全稱
    if (!HW.aliasToCanonical) HW.aliasToCanonical = new Map();
    m.forEach((full, short) => {
      HW.aliasToCanonical.set(short, full);
      HW.aliasToCanonical.set(normalizeText(full), full);
    });
    return data;
  }

  function isShortForm(word) {
    if (!HW.shortToFull || !HW.shortToFull.size) return false;
    return HW.shortToFull.has(normalizeText(word));
  }

  function expandShortForm(word) {
    if (!word) return word;
    const n = normalizeText(word);
    if (HW.shortToFull && HW.shortToFull.has(n)) return HW.shortToFull.get(n);
    return word;
  }

  function rebuildNounSet() {
    const set = new Set();
    const regMap = new Map();
    (HW.candidates?.candidates || []).forEach((c) => {
      const w = typeof c === 'string' ? c : c.word;
      const pos = typeof c === 'string' ? '名詞' : c.pos || '名詞';
      const reg = typeof c === 'string' ? 'written' : c.register || 'written';
      if (w && pos === '名詞') {
        const n = normalizeText(w);
        set.add(n);
        regMap.set(n, reg);
      }
    });
    if (HW.lexicon) {
      HW.lexicon.forEach((v, w) => {
        if (!v.pos || v.pos === '名詞') set.add(normalizeText(w));
      });
    }
    if (HW.aliasToCanonical) {
      HW.aliasToCanonical.forEach((_, a) => set.add(normalizeText(a)));
    }
    if (HW.puzzle?.aliases) {
      Object.keys(HW.puzzle.aliases).forEach((a) => set.add(normalizeText(a)));
    }
    if (HW.puzzle?.rankings_by_word) {
      Object.keys(HW.puzzle.rankings_by_word).forEach((w) => set.add(normalizeText(w)));
    }
    HW.nounSet = set;
    HW.registerByWord = regMap;
  }

  function wordRegister(word) {
    const n = normalizeText(word);
    if (!n) return null;
    if (HW.registerByWord && HW.registerByWord.has(n)) {
      return HW.registerByWord.get(n);
    }
    return null;
  }

  function isColloquialWord(word) {
    return wordRegister(word) === 'colloquial';
  }

  function nounPool(opts = {}) {
    const list = (HW.candidates?.candidates || []).filter((c) => {
      const w = typeof c === 'string' ? c : c.word;
      const pos = typeof c === 'string' ? '名詞' : c.pos || '名詞';
      const reg = typeof c === 'string' ? 'written' : c.register || 'written';
      if (!w || pos !== '名詞') return false;
      if (opts.writtenOnly !== false && reg === 'colloquial') return false;
      const len = String(w).length;
      return len >= 1 && len <= 4;
    });
    return list.length
      ? list.map((c) => (typeof c === 'string' ? c : c.word))
      : ['茶餐廳', '雪櫃', '點心', '冷氣', '醫院', '電腦', '的士', '港鐵', '菠蘿油', '奶茶'];
  }

  /** 兩詞是否同一組漢字、只係次序唔同（例如 感覺↔覺感） */
  function isCharAnagram(a, b) {
    const na = normalizeText(a);
    const nb = normalizeText(b);
    if (!na || !nb || na === nb || na.length !== nb.length) return false;
    if (na.length < 2) return false;
    return [...na].sort().join('') === [...nb].sort().join('');
  }

  function isBrandWord(word) {
    const brands = HW.brandLinks?.brands;
    if (!brands) return false;
    const n = normalizeText(word);
    if (!n) return false;
    if (brands[word] || brands[n]) return true;
    return Object.keys(brands).some((b) => normalizeText(b) === n);
  }

  /** 去掉書名號等標點，方便對照詞表 */
  function stripHintMarks(word) {
    return normalizeText(word).replace(/[《》〈〉「」『』【】〔〕\[\]]/g, '');
  }

  function isTitleOrAuthorWord(word) {
    const set = HW.titleAuthorSet;
    if (!set || !set.size) return false;
    const n = stripHintMarks(word);
    return !!(n && set.has(n));
  }

  async function loadTitleAuthors(url) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error('title_authors ' + res.status);
    const data = await res.json();
    const set = new Set();
    const buckets = [
      ...(data.authors || []),
      ...(data.titles || []),
      ...(data.painters || []),
      ...(data.artworks || []),
      ...(data.history || []),
      ...(data.common || []),
      ...(data.words || []),
    ];
    buckets.forEach((w) => {
      const n = stripHintMarks(w);
      if (n) set.add(n);
    });
    HW.titleAuthorSet = set;
    HW.titleAuthors = data;
    return set;
  }

  async function loadHintVocab(url) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error('hint_vocab ' + res.status);
    const data = await res.json();
    const set = new Set();
    (data.words || []).forEach((w) => {
      const n = normalizeText(w);
      if (n) set.add(n);
    });
    HW.hintVocab = set;
    return set;
  }

  /**
   * 提示長度：一般 1–4 字；書名／作者／已知長詞最多 8 漢字（可夾少量拉丁如 X）。
   */
  function hintShapeOk(word) {
    const n = stripHintMarks(word);
    if (!n) return false;
    if (!/^[\u4e00-\u9fffA-Za-z0-9·・．.‧'’]+$/.test(n)) return false;
    const cjk = (n.match(/[\u4e00-\u9fff]/g) || []).length;
    if (cjk < 1) return false;
    if (cjk <= 4) return true;
    if (cjk > 8) return false;
    // 超過 4 字：只收書名／作者／詞庫／品牌等已知項，防自創長串
    return isTitleOrAuthorWord(n)
      || isBrandWord(n)
      || !!(HW.hintVocab?.has(n))
      || !!(HW.nounSet?.has(n))
      || !!(HW.lexicon?.has(n) || HW.lexicon?.has(word));
  }

  /** 提示必須係真實詞（words.hk／名詞庫／別名／品牌／書名作者），唔收「覺感」呢類假詞 */
  function isKnownHintWord(word) {
    const n = stripHintMarks(word);
    if (!n) return false;
    if (HW.hintVocab?.has(n)) return true;
    if (HW.nounSet?.has(n)) return true;
    if (isTitleOrAuthorWord(n)) return true;
    const canon = canonicalize(word);
    const canonN = stripHintMarks(canon);
    if (HW.lexicon?.has(canon) || HW.lexicon?.has(word) || HW.lexicon?.has(n) || HW.lexicon?.has(canonN)) {
      return true;
    }
    if (HW.aliasToCanonical?.has(n) || HW.aliasToCanonical?.has(word) || HW.aliasToCanonical?.has(canon)) {
      return true;
    }
    if (isBrandWord(word) || isBrandWord(n)) return true;
    return false;
  }

  /**
   * 提示詞：中文／粵語唔限名詞——動詞（淥／焗／炒）、形容詞（腥／脆／邪惡）都得。
   * 真實詞（hint_vocab／詞庫／品牌／書名作者）；一般 1–4 字，書名可至 8 字。
   */
  function isHintWord(word, opts = {}) {
    const n = stripHintMarks(word);
    if (!hintShapeOk(n)) return false;
    // 預設仍擋已標口語嘅信封詞（屋企／叮叮車）；可用 allowColloquial 放寬
    if (opts.allowColloquial !== true && isColloquialWord(n)) return false;
    // 詞表未載入時寬鬆；載入後必須係已知真實詞
    const vocabReady = (HW.hintVocab && HW.hintVocab.size > 100)
      || (HW.nounSet && HW.nounSet.size >= 50)
      || (HW.titleAuthorSet && HW.titleAuthorSet.size > 20);
    if (!vocabReady) return true;
    return isKnownHintWord(n);
  }

  /** @deprecated 提示請用 isHintWord；保留畀舊呼叫／信封名詞檢查 */
  function isNounWord(word, opts = {}) {
    if (opts.forHint || opts.requireKnown) {
      return isHintWord(word, {
        allowColloquial: opts.writtenOnly === false || opts.allowColloquial === true,
      });
    }
    const n = stripHintMarks(word);
    if (!n || !/^[\u4e00-\u9fff]{1,4}$/.test(n)) return false;
    if (opts.writtenOnly !== false && isColloquialWord(n)) return false;
    if (!HW.nounSet || HW.nounSet.size < 50) return true;
    if (HW.nounSet.has(n)) return true;
    if (opts.requireKnown !== false) return isKnownHintWord(word);
    return true;
  }

  function dealEnvelopes(playerIds, opts = {}) {
    const pool = shuffle(nounPool(opts));
    const size = opts.size || HW.ENVELOPE_SIZE;
    const out = {};
    let i = 0;
    playerIds.forEach((pid) => {
      const words = [];
      while (words.length < size && i < pool.length) {
        words.push(pool[i++]);
      }
      // 若詞庫唔夠，循環補
      while (words.length < size) {
        words.push(pool[words.length % pool.length]);
      }
      out[pid] = words;
    });
    return out;
  }

  function pickSecretWord(opts = {}) {
    const pool = nounPool(opts);
    return pool[Math.floor(Math.random() * pool.length)];
  }

  /** 大回合倍率：R1=1，R2=2 */
  function scoreMultiplier(bigRound) {
    return Number(bigRound) >= 2 ? 2 : 1;
  }

  /** 該階段防守分（未倍率） */
  function defensePointsForStage(stage) {
    const s = Math.max(1, Math.min(3, Number(stage) || 1));
    return s; // 1 / 2 / 3
  }

  function shuffle(arr) {
    const a = arr.slice();
    for (let i = a.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  }

  global.HiddenWords = {
    HW,
    normalizeText,
    roomCode,
    getScoreApi,
    setScoreApi(url) {
      try {
        if (typeof localStorage !== 'undefined') {
          localStorage.setItem('hw_score_api', String(url || '').trim());
        }
      } catch (_) {
        /* ignore */
      }
    },
    loadPuzzle,
    setPuzzle,
    loadCultureLinks,
    setCultureLinks,
    loadBrandLinks,
    mergeBrandLinks,
    loadHybridIndex,
    loadNeighborIndex,
    lookupNeighborPercent,
    loadCandidates,
    loadLexicon,
    getSenses,
    jyutpingSignal,
    snapPercent,
    formatPercent,
    applyHintPercentFloor,
    calibratePercent,
    boostSemanticPercent,
    MIN_HINT_PERCENT,
    rebuildNounSet,
    nounPool,
    isNounWord,
    isHintWord,
    isKnownHintWord,
    isBrandWord,
    isTitleOrAuthorWord,
    isCharAnagram,
    loadHintVocab,
    loadTitleAuthors,
    stripHintMarks,
    isColloquialWord,
    wordRegister,
    loadShortForms,
    isShortForm,
    expandShortForm,
    canonicalize,
    isAliasOf,
    definitionPercent,
    dealEnvelopes,
    pickSecretWord,
    scoreMultiplier,
    defensePointsForStage,
    shuffle,
    lookupCultureEdge,
    resolveWord,
    lookupRanking,
    estimateRankFromScore,
    ensureEmbedder,
    scoreSimilarity,
    lexicalPercent,
    roomRef,
    vaultRef,
    ensureFirebaseAuth,
    publicStateFromSnap,
    asArray,
    normalizeEnvelopes,
  };
})(typeof window !== 'undefined' ? window : globalThis);
