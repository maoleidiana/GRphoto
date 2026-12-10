// ============================================================
// Photography Collection Adapter for 100bcards
// Keeps 100% of original WebGL pack-tearing, ceremony, audio,
// level, market & trophy mechanics while replacing card content
// with your photography collection from ./photos_pack/photos.json
// ============================================================

const PHOTO_ID_OFFSET = 900_000_000;
const OVERRIDES_KEY = 'photo-archive-overrides-v1';
const MODE_KEY = 'photo-archive-mode-v1';
const PACK_BASE = './photos_pack/';

export const PHOTO_AXES = ['构图', '光影', '色彩', '情绪', '瞬间', '稀缺'];
export const TIER_KEYS = ['N', 'R', 'SR', 'SSR', 'UR'];
export const TIER_LABELS = ['日常 N', '精选 R', '佳作 SR', '典藏 SSR', '传世 UR'];

const TIER_SCORE_BOUNDS = [
  [58, 78],   // N
  [80, 98],   // R
  [104, 128], // SR
  [136, 164], // SSR
  [172, 196], // UR
];

const imagePreloadCache = new Map();

function hashInt(str, salt = 0) {
  let h = 2166136261 ^ salt;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function rand01(str, salt = 0) {
  return (hashInt(str, salt) % 100000) / 100000;
}

function parseShutterSeconds(shutter) {
  if (!shutter) return null;
  const s = String(shutter).trim().toLowerCase().replace(/s$/, '');
  if (s.includes('/')) {
    const [a, b] = s.split('/').map(Number);
    return b ? a / b : null;
  }
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

function parseAperture(ap) {
  if (!ap) return null;
  const m = String(ap).match(/([\d.]+)/);
  return m ? Number(m[1]) : null;
}

function parseTimeOfDay(timeStr) {
  if (!timeStr) return { minutes: 780, pct: 54, period: '午后' };
  const m = String(timeStr).match(/^(\d{1,2}):(\d{2})/);
  if (!m) return { minutes: 780, pct: 54, period: '午后' };
  const hh = Number(m[1]);
  const mm = Number(m[2]);
  const minutes = hh * 60 + mm;
  const pct = Math.max(2, Math.min(98, (minutes / 1440) * 100));
  let period = '白天';
  if (hh < 5) period = '凌晨深夜';
  else if (hh < 7) period = '清晨微光';
  else if (hh < 11) period = '上午';
  else if (hh < 14) period = '正午';
  else if (hh < 17) period = '午后';
  else if (hh < 19) period = '黄金时刻';
  else if (hh < 21) period = '暮色蓝调';
  else period = '夜色街头';
  return { minutes, pct, period, hh, mm };
}

function buildPhotoTags(raw, tier, ov) {
  const ex = raw.exif || {};
  const tags = [];
  const push = (name, tagTier, desc) => {
    if (!name || tags.some((t) => t.name === name)) return;
    tags.push({ name, tier: Math.max(0, Math.min(4, tagTier)), desc });
  };

  // First: real Apple Vision scene/subject tags if present!
  if (Array.isArray(raw.aiTags)) {
    for (const t of raw.aiTags) {
      push(t.name, Number.isInteger(t.tier) ? t.tier : tier, t.desc || 'Apple Vision 视觉识别场景词条。');
    }
  }

  const tod = parseTimeOfDay(ex.time);
  if (tod.period === '黄金时刻') push('黄金时刻', Math.max(2, tier), '日落前后柔和低角度暖光，质感与立体感最迷人。');
  else if (tod.period === '暮色蓝调') push('蓝调时刻', Math.max(2, tier), '天色转深蓝、街灯初亮时的冷暖光影交汇。');
  else if (tod.period === '清晨微光') push('清晨守候', Math.max(2, tier), '趁城市尚未完全苏醒时按下的安静快门。');
  else if (tod.period === '凌晨深夜' || tod.period === '夜色街头') push('夜色扫街', Math.max(1, tier), '在霓虹、路灯与暗影中捕捉夜晚情绪。');

  const focal35 = ex.focal35 || ex.focal || '';
  if (focal35 === '28mm') push('28mm街头', Math.max(1, tier - 1), '经典 28mm 广角人文视野，临场感与环境叙事兼备。');
  else if (focal35 === '40mm') push('40mm人文', Math.max(1, tier - 1), '贴近人眼视角的 40mm 焦段，克制而有故事感。');
  else if (focal35) push(focal35, Math.max(0, tier - 1), `使用 ${focal35} 焦段记录的画面视角。`);

  const ap = parseAperture(ex.aperture);
  if (ap !== null && ap <= 2.8) push('大光圈虚化', Math.max(1, tier - 1), `${ex.aperture} 带来通透进光与柔和前景/背景层次。`);
  else if (ap !== null && ap >= 8) push('超焦距锐度', Math.max(1, tier - 1), `${ex.aperture} 小光圈全画面清晰利落，适合街头抓拍。`);

  const sec = parseShutterSeconds(ex.shutter);
  if (sec !== null && sec <= 1 / 500) push('高速凝结', Math.max(1, tier), `${ex.shutter} 瞬间定格动态，抓住转瞬即逝的节奏。`);
  else if (sec !== null && sec >= 1 / 20) push('慢门流动', Math.max(2, tier), `${ex.shutter} 刻意保留时间轨迹与光影流动。`);

  const iso = Number(ex.iso) || 0;
  if (iso >= 1600) push('暗夜高感', Math.max(1, tier - 1), `ISO ${iso} 在弱光现场果断按下快门，保留胶片感颗粒。`);

  if (ex.ev && ex.ev.startsWith('-')) push('负曝压暗', Math.max(1, tier - 1), `${ex.ev} 经典理光负曝光补偿，压住高光、强化暗部氛围。`);

  if (raw.aspect === 'portrait') push('竖幅满画幅', Math.max(1, tier), '2:3 竖向构图，在卡面上以 Full-Art 全画幅呈现。');
  else if (raw.aspect === 'landscape') push('横幅电影感', Math.max(0, tier - 1), '横向宽阔视野，适合讲述空间与环境关系。');

  const series = (ov?.series || raw.series || '').trim();
  if (series) push(series, Math.max(1, tier), `收录于「${series}」系列。`);

  if (tier === 4) push('决定性瞬间', 4, '全摄影集里万里挑一的传世单帧。');
  else if (tier === 3) push('压箱底佳作', 3, '光影、情绪与构图兼具的年度代表作。');

  // Ensure at least 3 tags
  if (tags.length < 3) {
    if (ex.camera) push(ex.camera.slice(0, 14), Math.max(0, tier - 1), `使用 ${ex.camera} 拍摄。`);
    push('快门切片', 0, '真实生活里被定格下来的瞬间。');
  }

  return tags.slice(0, 6);
}

function defaultTierForRaw(raw) {
  if (Number.isInteger(raw.tier) && raw.tier >= 0 && raw.tier <= 4) return raw.tier;
  if (Number.isInteger(raw.rating) && raw.rating >= 1 && raw.rating <= 5) return raw.rating - 1;

  // Deterministic realistic pyramid (N ~46%, R ~28%, SR ~15%, SSR ~8%, UR ~3%)
  // with subtle EXIF atmosphere boost for golden/blue hour & night shots
  let r = rand01(raw.id || raw.filename, 1337);
  const ex = raw.exif || {};
  const tod = parseTimeOfDay(ex.time);
  const sec = parseShutterSeconds(ex.shutter);
  let bonus = 0;
  if (tod.period === '黄金时刻' || tod.period === '暮色蓝调') bonus += 0.04;
  if (tod.period === '清晨微光' || tod.period === '凌晨深夜') bonus += 0.03;
  if (sec !== null && sec >= 0.25) bonus += 0.03;
  r = Math.min(0.9999, r + bonus);

  if (r >= 0.97) return 4;
  if (r >= 0.89) return 3;
  if (r >= 0.74) return 2;
  if (r >= 0.46) return 1;
  return 0;
}

class PhotoModeManager {
  constructor() {
    this.enabled = false;
    this.available = false;
    this.manifest = null;
    this.photos = [];
    this.byIndex = new Map();
    this.overrides = this._loadOverrides();
    this.userPreference = this._loadModePref();
    this.isAdmin = this._detectAdmin();
    this.config = {
      title: '光影切片',
      tagline: '从我的摄影集里，随机撕开一帧决定性瞬间！',
    };
  }

  _detectAdmin() {
    try {
      const sp = new URLSearchParams(location.search);
      if (sp.get('admin') === '1') {
        sessionStorage.setItem('photo-archive-admin', '1');
        return true;
      }
      if (sp.get('admin') === '0') {
        sessionStorage.removeItem('photo-archive-admin');
        return false;
      }
      return sessionStorage.getItem('photo-archive-admin') === '1';
    } catch {
      return false;
    }
  }

  _loadOverrides() {
    try {
      const raw = localStorage.getItem(OVERRIDES_KEY);
      return raw ? JSON.parse(raw) : {};
    } catch {
      return {};
    }
  }

  _saveOverrides() {
    try {
      localStorage.setItem(OVERRIDES_KEY, JSON.stringify(this.overrides));
    } catch {}
  }

  _loadModePref() {
    try {
      return localStorage.getItem(MODE_KEY); // 'photo' | 'human' | null
    } catch {
      return null;
    }
  }

  setModePreference(mode) {
    this.userPreference = mode;
    try {
      localStorage.setItem(MODE_KEY, mode);
    } catch {}
  }

  async init() {
    try {
      const res = await fetch(`${PACK_BASE}photos.json?t=${Date.now()}`, { cache: 'no-store' });
      if (!res.ok) return false;
      const data = await res.json();
      if (!data || !Array.isArray(data.photos) || data.photos.length === 0) return false;
      this.manifest = data;
      this.photos = data.photos;
      this.available = true;
      if (data.title) this.config.title = data.title;
      if (data.tagline) this.config.tagline = data.tagline;

      this.byIndex.clear();
      this.photos.forEach((p, idx) => {
        this.byIndex.set(idx + 1, { raw: p, idx });
      });

      this.enabled = this.userPreference !== 'human';
      return this.enabled;
    } catch {
      return false;
    }
  }

  getStoreName() {
    return this.enabled ? 'photo-archive-gr-1' : 'human-archive-pixel-2';
  }

  getCount() {
    return this.photos.length;
  }

  isPhotoId(id) {
    const idx = Number(id) - PHOTO_ID_OFFSET;
    return Number.isInteger(idx) && idx >= 1 && idx <= this.photos.length;
  }

  isValidPhotoKey(key) {
    if (typeof key !== 'string' || !/^\d{1,12}:0$/.test(key)) return false;
    const id = Number(key.split(':')[0]);
    return this.isPhotoId(id);
  }

  getOverride(photoId) {
    return this.overrides[photoId] || {};
  }

  setOverride(photoId, patch) {
    this.overrides[photoId] = { ...(this.overrides[photoId] || {}), ...patch };
    this._saveOverrides();
  }

  resetOverride(photoId) {
    delete this.overrides[photoId];
    this._saveOverrides();
  }

  exportOverridesJson() {
    return JSON.stringify(
      { format: 'photo-archive-overrides-v1', exportedAt: new Date().toISOString(), overrides: this.overrides },
      null,
      2
    );
  }

  importOverridesJson(text) {
    const parsed = JSON.parse(text);
    const incoming = parsed?.overrides || parsed;
    if (!incoming || typeof incoming !== 'object') throw new Error('无效的分级文件');
    this.overrides = { ...this.overrides, ...incoming };
    this._saveOverrides();
    return Object.keys(incoming).length;
  }

  getEffectiveTier(raw) {
    const ov = this.overrides[raw.id];
    if (ov && Number.isInteger(ov.tier) && ov.tier >= 0 && ov.tier <= 4) return ov.tier;
    return defaultTierForRaw(raw);
  }

  getTierCounts() {
    const counts = [0, 0, 0, 0, 0];
    for (const raw of this.photos) counts[this.getEffectiveTier(raw)]++;
    return counts;
  }

  photoToPerson(oneBasedIndex) {
    const entry = this.byIndex.get(oneBasedIndex);
    if (!entry) return null;
    const { raw } = entry;
    const ov = this.overrides[raw.id] || {};
    const tier = this.getEffectiveTier(raw);
    const ex = raw.exif || {};
    const id = PHOTO_ID_OFFSET + oneBasedIndex;

    const [minS, maxS] = TIER_SCORE_BOUNDS[tier];
    const hasOverrideTier = Number.isInteger(ov.tier) && ov.tier !== raw.tier;
    const score = (!hasOverrideTier && Number.isFinite(raw.score))
      ? Math.round(raw.score)
      : Math.round(minS + rand01(raw.id, 19) * (maxS - minS));

    const total = Math.max(1, this.photos.length);
    const attributes = PHOTO_AXES.map((name, i) => {
      let val, rank;
      if (Array.isArray(raw.radar) && raw.radar.length === 6 && Number.isFinite(raw.radar[i])) {
        val = Math.max(35, Math.min(198, Math.round(raw.radar[i])));
        rank = (Array.isArray(raw.radarRanks) && Number.isFinite(raw.radarRanks[i]))
          ? Math.max(1, Math.min(total, Math.round(raw.radarRanks[i])))
          : Math.max(1, Math.min(total, Math.round(((200 - val) / 170) * total)));
      } else {
        const jitter = (rand01(raw.id, 100 + i * 31) - 0.35) * 26;
        const base = minS + (maxS - minS) * 0.55 + jitter;
        val = Math.max(35, Math.min(198, Math.round(base)));
        const pct = Math.max(0.002, Math.min(0.99, (200 - val) / 170));
        rank = Math.max(1, Math.min(total, Math.round(pct * total)));
      }
      const aTier = val >= 168 ? 4 : val >= 134 ? 3 : val >= 102 ? 2 : val >= 78 ? 1 : 0;
      return { name, score: val, rank, scoreRank: rank, tier: aTier };
    });

    const photoTags = buildPhotoTags(raw, tier, ov);
    const tod = parseTimeOfDay(ex.time);
    const defaultTitle = raw.aiTitle || raw.title || raw.filename || `Frame #${oneBasedIndex}`;
    const title = (ov.title || defaultTitle).trim();
    const location = (ov.location || raw.location || '').trim();
    const series = (ov.series || raw.series || '').trim();
    const note = (ov.note ?? raw.note ?? '').trim();

    const yearMatch = String(ex.date || '').match(/^(\d{4})/);
    const year = yearMatch ? Number(yearMatch[1]) : new Date().getFullYear();

    const cardUrl = raw.card.startsWith('http') || raw.card.startsWith('./') || raw.card.startsWith('/')
      ? raw.card
      : PACK_BASE + raw.card;
    const thumbUrl = raw.thumb.startsWith('http') || raw.thumb.startsWith('./') || raw.thumb.startsWith('/')
      ? raw.thumb
      : PACK_BASE + raw.thumb;
    const fullUrl = raw.full
      ? (raw.full.startsWith('http') || raw.full.startsWith('./') || raw.full.startsWith('/') ? raw.full : PACK_BASE + raw.full)
      : cardUrl;

    return {
      isPhoto: true,
      id,
      age: 0,
      life: 24 * 60,
      remaining: 0,
      name: title,
      female: false,
      birth: year,
      year,
      region: series || (raw.aspect === 'portrait' ? '竖幅作品' : '横幅作品'),
      era: ex.camera || '摄影集',
      role: ex.focal35 || ex.focal || '',
      wish: note,
      wishId: 0,
      tier,
      score,
      x: Math.pow(10, -tier),
      attributes,
      tags: photoTags.map((t, idx) => ({ i: idx, tier: t.tier, rank: Math.max(1, Math.round((1 - (t.tier + 1) / 6) * total)) })),
      photoTags,
      photo: {
        rawId: raw.id,
        index: oneBasedIndex,
        serial: raw.serial || String(oneBasedIndex).padStart(5, '0'),
        filename: raw.filename,
        aspect: raw.aspect || (raw.height > raw.width ? 'portrait' : 'landscape'),
        width: raw.width || 1440,
        height: raw.height || 960,
        cardUrl,
        thumbUrl,
        fullUrl,
        series,
        location,
        note,
        tod,
        exif: ex,
      },
    };
  }

  loadPhotoByKey(key) {
    const id = Number(String(key).split(':')[0]);
    const idx = id - PHOTO_ID_OFFSET;
    return this.photoToPerson(idx) || this.photoToPerson(1);
  }

  preloadPhoto(person) {
    const url = person?.photo?.cardUrl;
    if (!url || imagePreloadCache.has(url)) return;
    const img = new Image();
    img.decoding = 'async';
    img.src = url;
    imagePreloadCache.set(url, img);
    if (typeof img.decode === 'function') {
      img.decode().catch(() => {});
    }
    // Keep cache bounded
    if (imagePreloadCache.size > 40) {
      const oldest = imagePreloadCache.keys().next().value;
      imagePreloadCache.delete(oldest);
    }
  }

  drawPhotoForPack(packKey, weights, famous = false, ownedKeys = new Set(), packDef = null) {
    const [kind] = String(packKey || 'base:1').split(':');

    // Filter candidate indices by exact photography pack filter
    let candidates = this.photos.map((raw, i) => ({ raw, idx: i + 1, tier: this.getEffectiveTier(raw) }));

    const filterFn = packDef?.photoFilter || PHOTO_PACK_FILTERS[kind];
    if (typeof filterFn === 'function') {
      const sub = candidates.filter((c) => filterFn(c.raw, c.tier));
      if (sub.length > 0) candidates = sub;
    }

    if (famous) {
      const high = candidates.filter((c) => c.tier >= 3);
      if (high.length > 0) candidates = high;
    }

    // Group by tier
    const byTier = [[], [], [], [], []];
    for (const c of candidates) byTier[c.tier].push(c);

    // Build weighted non-empty tier buckets using original 100bcards weights
    const w = Array.isArray(weights) && weights.length === 5 ? weights : [0.5, 0.28, 0.14, 0.06, 0.02];
    const activeTiers = [];
    for (let t = 0; t < 5; t++) {
      if (byTier[t].length > 0) {
        const baseW = Number(w[t]) || 0;
        if (famous && t < 3 && (byTier[3].length || byTier[4].length)) continue;
        if (baseW > 0 || famous) {
          activeTiers.push({ tier: t, weight: famous ? (t === 4 ? 0.08 : t === 3 ? 0.92 : 0.01) : baseW });
        }
      }
    }
    // Fallback if pack weights had 0 for all available tiers in this subset
    if (activeTiers.length === 0) {
      for (let t = 0; t < 5; t++) {
        if (byTier[t].length > 0) activeTiers.push({ tier: t, weight: 1 });
      }
    }
    const totalW = activeTiers.reduce((s, x) => s + x.weight, 0) || 1;
    let roll = Math.random() * totalW;
    let chosenTier = activeTiers[activeTiers.length - 1].tier;
    for (const item of activeTiers) {
      roll -= item.weight;
      if (roll <= 0) {
        chosenTier = item.tier;
        break;
      }
    }

    const bucket = byTier[chosenTier];
    // Slight preference (65%) for unowned photos inside the chosen tier so collecting 1,400+ photos feels rewarding
    const unowned = bucket.filter((c) => !ownedKeys.has(`${PHOTO_ID_OFFSET + c.idx}:0`));
    const pool = unowned.length > 0 && Math.random() < 0.65 ? unowned : bucket;
    const picked = pool[Math.floor(Math.random() * pool.length)];

    const person = this.photoToPerson(picked.idx);
    this.preloadPhoto(person);
    return person;
  }

  installPhotoPacks(PACK_KINDS, BASE_CARD_WEIGHTS) {
    // Clear all historical / regional packs when in Photography Mode
    for (const k of Object.keys(PACK_KINDS)) delete PACK_KINDS[k];

    const RARE_W = [0, 500, 100, 15, 2];
    const SUPER_W = [0, 0, 100, 22, 4];
    const GOLD_W = [0, 0, 0, 92, 8];

    const add = (key, name, shelf, weights, photoArt, extra = {}) => {
      PACK_KINDS[key] = {
        name,
        shelf,
        groups: null,
        weights,
        lon: null,
        photoArt,
        ...extra,
      };
    };

    // Base pack (main starting pack)
    add('base', '基础胶片包', undefined, BASE_CARD_WEIGHTS, { bg1: '#232046', bg2: '#0e1024', fg: '#f4e6c4', ac: '#78b8ff', icon: 'aperture' });

    // ---- 1. 光线与时刻 (Normal Shelf) ----
    add('phMorning', '清晨微光包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#c47b4e', bg2: '#57332e', fg: '#fff1d0', ac: '#ffd37d', icon: 'sunrise' });
    add('phGolden', '黄金时刻包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#b85c28', bg2: '#4e2012', fg: '#ffe7b3', ac: '#ffb347', icon: 'sunset' });
    add('phNight', '夜色街头包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#1a274f', bg2: '#0a0f24', fg: '#dce8ff', ac: '#ffcf70', icon: 'moon' });

    // ---- 2. 画面题材 (Normal Shelf, Apple Vision real tags) ----
    add('phStreet', '街头人文包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#7d3030', bg2: '#331215', fg: '#fae8d2', ac: '#f2a65a', icon: 'street' });
    add('phArch', '建筑空间包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#35506b', bg2: '#162433', fg: '#e8eff7', ac: '#95c4eb', icon: 'arch' });
    add('phSky', '天光云影包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#2b6b9c', bg2: '#133554', fg: '#ffffff', ac: '#a6dcff', icon: 'cloud' });
    add('phNature', '草木自然包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#235e46', bg2: '#0e2c20', fg: '#e3f5e8', ac: '#88d9a6', icon: 'leaf' });
    add('phWindow', '窗边静物包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#7c5a3c', bg2: '#362417', fg: '#f9eed9', ac: '#e5b97a', icon: 'window' });
    add('phPeople', '人间烟火包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#9e4738', bg2: '#421a15', fg: '#fff0dc', ac: '#f5b971', icon: 'people' });

    // ---- 3. GR 拍摄习惯 & 画幅 (Normal Shelf) ----
    add('phPortrait', '竖幅满画幅包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#6e233e', bg2: '#2d0c19', fg: '#ffe9f0', ac: '#f4a2b8', icon: 'portrait' });
    add('phLandscape', '横幅电影感包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#1d4d5c', bg2: '#0b222b', fg: '#e3f6fa', ac: '#7fd6e8', icon: 'landscape' });
    add('phNegEv', '负曝暗调包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#2c2c34', bg2: '#111116', fg: '#f0ece1', ac: '#d4a359', icon: 'ev' });
    add('phStopped', '小光圈街拍包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#425263', bg2: '#1b232c', fg: '#eef3f8', ac: '#9bb8d3', icon: 'aperture' });

    // ---- 4. 月份胶卷 (Normal Shelf) ----
    add('phMay', '5月胶卷包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#26685e', bg2: '#10302b', fg: '#e8faf6', ac: '#8ee0cf', icon: 'film' });
    add('phJun', '6月胶卷包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#2e5c8a', bg2: '#142a42', fg: '#ebf4ff', ac: '#8fc2f5', icon: 'film' });
    add('phJul', '7月胶卷包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#a86424', bg2: '#47280b', fg: '#fff2d9', ac: '#f5c36c', icon: 'film' });
    add('phAutumn', '秋冬胶卷包', 'normal', BASE_CARD_WEIGHTS, { bg1: '#853c28', bg2: '#38170e', fg: '#fcead9', ac: '#e89d6b', icon: 'film' });

    // ---- 5. 精选蓝包 (Blue Foil, 保底 R 起) ----
    add('rare', '精选蓝包', 'blue', RARE_W, { fg: '#ffffff', ac: '#bfe0ff', icon: 'aperture' });
    add('phStreetRare', '精选街头包', 'blue', RARE_W, { fg: '#ffffff', ac: '#bfe0ff', icon: 'street' });
    add('phPortraitRare', '精选竖幅包', 'blue', RARE_W, { fg: '#ffffff', ac: '#bfe0ff', icon: 'portrait' });
    add('phGoldenRare', '精选黄金包', 'blue', RARE_W, { fg: '#ffffff', ac: '#ffe6a3', icon: 'sunset' });

    // ---- 6. 高能紫包 & 六维大师包 (Purple Foil) ----
    add('superRare', '超稀有紫包', 'purple', SUPER_W, { fg: '#ffffff', ac: '#f3d8ff', icon: 'spark' });
    add('mega', '十连精选包', 'purple', RARE_W, { fg: '#ffffff', ac: '#f3d8ff', icon: 'film' });
    add('phComp', '构图大师包', 'purple', SUPER_W, { fg: '#ffffff', ac: '#e8c7ff', icon: 'radar' });
    add('phLight', '光影魔术包', 'purple', SUPER_W, { fg: '#ffffff', ac: '#ffe8a8', icon: 'sunset' });
    add('phColor', '色彩美学包', 'purple', SUPER_W, { fg: '#ffffff', ac: '#ffd0ec', icon: 'spark' });
    add('phMood', '情绪氛围包', 'purple', SUPER_W, { fg: '#ffffff', ac: '#c7d8ff', icon: 'moon' });
    add('phMoment', '决定性瞬间包', 'purple', SUPER_W, { fg: '#ffffff', ac: '#ffe1a0', icon: 'aperture' });

    // ---- 7. 黄金典藏包 (Gold Foil, 保底 SSR / 高爆 UR) ----
    add('gold', '黄金典藏包', 'gold', GOLD_W, { fg: '#fff9e6', ac: '#4a2c05', icon: 'crown' });
    add('goldFamous', '传世黄金包', 'gold', GOLD_W, { fg: '#fff9e6', ac: '#4a2c05', icon: 'crown' }, { famous: { regularTiers: [3], urChance: 0.08 } });
  }

  getLightboxMarkup() {
    return `
      <div id="photoLightbox" class="photo-lightbox" hidden>
        <button type="button" class="photo-lb-close" id="photoLbClose" aria-label="关闭原图">✕</button>
        <img id="photoLbImg" class="photo-lb-img" alt="" />
        <div id="photoLbCaption" class="photo-lb-caption"></div>
      </div>
    `;
  }
}

function hasAnyScene(raw, names) {
  return (raw.aiTags || []).some((t) => names.includes(t.name));
}

function photoHour(raw) {
  const m = String(raw.exif?.time || '').match(/^(\d{1,2}):/);
  return m ? Number(m[1]) : 12;
}

function axisAtLeast(raw, axisIndex, minVal = 118) {
  return Array.isArray(raw.radar) && Number(raw.radar[axisIndex]) >= minVal;
}

const PHOTO_PACK_FILTERS = {
  phMorning: (r) => { const h = photoHour(r); return h >= 5 && h <= 9; },
  phGolden: (r) => { const h = photoHour(r); return h >= 16 && h <= 18; },
  phNight: (r) => { const h = photoHour(r); return h >= 19 || h < 5; },
  phStreet: (r) => hasAnyScene(r, ['街头人文', '街头招牌', '川流人群', '车流光影', '骑行剪影', '轨道行迹', '延伸长路']),
  phArch: (r) => hasAnyScene(r, ['建筑空间', '建筑几何', '展厅美学', '阶梯线条', '城市天际', '摩天楼影', '桥梁纵深']),
  phSky: (r) => hasAnyScene(r, ['天光云影', '云海层次', '霞光日落', '晨曦日出', '山河远景', '蔚蓝海境']),
  phNature: (r) => hasAnyScene(r, ['草木生机', '枝影婆娑', '林间深处', '花影细节', '水波粼粼', '河岸风景', '静谧湖面', '海岸微光']),
  phWindow: (r) => hasAnyScene(r, ['窗边光影', '室内微光', '咖啡时光', '烟火食光', '店角氛围', '镜像倒影']),
  phPeople: (r) => hasAnyScene(r, ['人间烟火', '行者入画', '人物神态', '川流人群']),
  phPortrait: (r) => r.aspect === 'portrait',
  phLandscape: (r) => r.aspect === 'landscape',
  phNegEv: (r) => String(r.exif?.ev || '').startsWith('-'),
  phStopped: (r) => { const ap = parseAperture(r.exif?.aperture); return ap !== null && ap >= 4; },
  phMay: (r) => String(r.exif?.date || '').startsWith('2026-05'),
  phJun: (r) => String(r.exif?.date || '').startsWith('2026-06'),
  phJul: (r) => String(r.exif?.date || '').startsWith('2026-07'),
  phAutumn: (r) => {
    const ym = String(r.exif?.date || '').slice(0, 7);
    return ym >= '2026-08';
  },
  phStreetRare: (r, t) => t >= 1 && PHOTO_PACK_FILTERS.phStreet(r),
  phPortraitRare: (r, t) => t >= 1 && r.aspect === 'portrait',
  phGoldenRare: (r, t) => t >= 1 && (PHOTO_PACK_FILTERS.phGolden(r) || PHOTO_PACK_FILTERS.phNight(r)),
  phComp: (r) => axisAtLeast(r, 0, 118),
  phLight: (r) => axisAtLeast(r, 1, 118),
  phColor: (r) => axisAtLeast(r, 2, 118),
  phMood: (r) => axisAtLeast(r, 3, 118),
  phMoment: (r) => axisAtLeast(r, 4, 118),
};

// Crisp vector emblems drawn onto the 104x150 3D WebGL foil pack label
export function paintPhotoPackEmblem(ctx, art, isFoil) {
  const cx = 52;
  const cy = isFoil ? 64 : 60;
  const fg = art.fg || '#ffffff';
  const ac = art.ac || '#ffd37d';

  ctx.save();
  ctx.translate(cx, cy);

  // Subtle circular medallion halo
  const halo = ctx.createRadialGradient(0, 0, 4, 0, 0, 30);
  halo.addColorStop(0, isFoil ? 'rgba(255,255,255,0.42)' : 'rgba(255,255,255,0.18)');
  halo.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = halo;
  ctx.beginPath();
  ctx.arc(0, 0, 30, 0, Math.PI * 2);
  ctx.fill();

  if (isFoil) {
    ctx.fillStyle = 'rgba(18, 14, 34, 0.36)';
    ctx.beginPath();
    ctx.arc(0, 0, 23, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,0.82)';
    ctx.lineWidth = 1.2;
    ctx.stroke();
  }

  ctx.fillStyle = fg;
  ctx.strokeStyle = fg;
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';

  const icon = art.icon || 'aperture';
  if (icon === 'aperture') {
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(0, 0, 17, 0, Math.PI * 2);
    ctx.stroke();
    ctx.lineWidth = 1.5;
    for (let i = 0; i < 6; i++) {
      const a = (i * Math.PI) / 3;
      const a2 = a + 1.05;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * 6.5, Math.sin(a) * 6.5);
      ctx.lineTo(Math.cos(a2) * 16.5, Math.sin(a2) * 16.5);
      ctx.stroke();
    }
    ctx.fillStyle = ac;
    ctx.beginPath();
    ctx.arc(0, 0, 3.6, 0, Math.PI * 2);
    ctx.fill();
  } else if (icon === 'sunrise' || icon === 'sunset') {
    ctx.fillStyle = ac;
    ctx.beginPath();
    ctx.arc(0, 3, 10, Math.PI, 0);
    ctx.fill();
    ctx.strokeStyle = fg;
    ctx.lineWidth = 1.8;
    ctx.beginPath();
    ctx.moveTo(-18, 4);
    ctx.lineTo(18, 4);
    ctx.moveTo(-12, 9);
    ctx.lineTo(12, 9);
    ctx.stroke();
    for (let i = 0; i < 5; i++) {
      const a = Math.PI + ((i + 1) * Math.PI) / 6;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * 13, 3 + Math.sin(a) * 13);
      ctx.lineTo(Math.cos(a) * 18, 3 + Math.sin(a) * 18);
      ctx.stroke();
    }
  } else if (icon === 'moon') {
    ctx.fillStyle = ac;
    ctx.beginPath();
    ctx.arc(-2, 0, 14, 0.3, Math.PI * 1.75);
    ctx.arc(5, -3, 11, Math.PI * 1.55, 0.45, true);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = fg;
    for (const [sx, sy, sr] of [[10, -10, 1.8], [14, 2, 1.3], [7, 10, 1.5]]) {
      ctx.beginPath();
      ctx.arc(sx, sy, sr, 0, Math.PI * 2);
      ctx.fill();
    }
  } else if (icon === 'street') {
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(-16, 15);
    ctx.lineTo(-4, -14);
    ctx.moveTo(16, 15);
    ctx.lineTo(4, -14);
    ctx.stroke();
    ctx.strokeStyle = ac;
    ctx.setLineDash([3, 3.5]);
    ctx.beginPath();
    ctx.moveTo(0, -12);
    ctx.lineTo(0, 15);
    ctx.stroke();
    ctx.setLineDash([]);
  } else if (icon === 'arch') {
    ctx.lineWidth = 1.8;
    ctx.strokeRect(-14, -8, 11, 24);
    ctx.strokeRect(-3, -16, 16, 32);
    ctx.fillStyle = ac;
    for (let y = -11; y <= 8; y += 6) {
      ctx.fillRect(1, y, 3, 3);
      ctx.fillRect(7, y, 3, 3);
    }
  } else if (icon === 'cloud') {
    ctx.fillStyle = fg;
    ctx.beginPath();
    ctx.arc(-8, 4, 7.5, 0, Math.PI * 2);
    ctx.arc(1, -2, 10, 0, Math.PI * 2);
    ctx.arc(10, 4, 7, 0, Math.PI * 2);
    ctx.fillRect(-8, 3, 18, 8.5);
    ctx.fill();
  } else if (icon === 'leaf') {
    ctx.fillStyle = ac;
    ctx.beginPath();
    ctx.moveTo(0, -16);
    ctx.bezierCurveTo(15, -8, 15, 8, 0, 14);
    ctx.bezierCurveTo(-15, 8, -15, -8, 0, -16);
    ctx.fill();
    ctx.strokeStyle = fg;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(0, -12);
    ctx.lineTo(0, 18);
    ctx.stroke();
  } else if (icon === 'window') {
    ctx.lineWidth = 2;
    ctx.strokeRect(-13, -15, 26, 30);
    ctx.beginPath();
    ctx.moveTo(0, -15);
    ctx.lineTo(0, 15);
    ctx.moveTo(-13, 0);
    ctx.lineTo(13, 0);
    ctx.stroke();
    ctx.fillStyle = ac;
    ctx.globalAlpha = 0.45;
    ctx.fillRect(-11, -13, 9, 11);
    ctx.globalAlpha = 1;
  } else if (icon === 'people') {
    ctx.beginPath();
    ctx.arc(-6, -8, 4.5, 0, Math.PI * 2);
    ctx.arc(6, -6, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.arc(-6, 12, 10, Math.PI, 0);
    ctx.fill();
    ctx.fillStyle = ac;
    ctx.beginPath();
    ctx.arc(6, 12, 8.5, Math.PI, 0);
    ctx.fill();
  } else if (icon === 'portrait') {
    ctx.lineWidth = 2;
    ctx.strokeRect(-11, -16, 22, 32);
    ctx.fillStyle = ac;
    ctx.fillRect(-7.5, -12.5, 15, 25);
  } else if (icon === 'landscape') {
    ctx.lineWidth = 2;
    ctx.strokeRect(-17, -11, 34, 22);
    ctx.fillStyle = ac;
    ctx.beginPath();
    ctx.moveTo(-13, 8);
    ctx.lineTo(-3, -4);
    ctx.lineTo(4, 4);
    ctx.lineTo(9, -1);
    ctx.lineTo(14, 8);
    ctx.closePath();
    ctx.fill();
  } else if (icon === 'ev') {
    ctx.lineWidth = 2;
    ctx.strokeRect(-15, -13, 30, 26);
    ctx.beginPath();
    ctx.moveTo(-15, 13);
    ctx.lineTo(15, -13);
    ctx.stroke();
    ctx.fillStyle = ac;
    ctx.font = '800 10px sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText('+', -7, -2);
    ctx.fillText('−', 7, 10);
  } else if (icon === 'film') {
    ctx.lineWidth = 1.8;
    ctx.strokeRect(-14, -15, 28, 30);
    ctx.fillStyle = ac;
    for (let y = -12; y <= 10; y += 6) {
      ctx.fillRect(-12, y, 3, 3.5);
      ctx.fillRect(9, y, 3, 3.5);
    }
    ctx.strokeRect(-6.5, -11, 13, 9);
    ctx.strokeRect(-6.5, 2, 13, 9);
  } else if (icon === 'radar') {
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    for (let i = 0; i < 6; i++) {
      const a = -Math.PI / 2 + (i * Math.PI) / 3;
      const x = Math.cos(a) * 16, y = Math.sin(a) * 16;
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.closePath();
    ctx.stroke();
    ctx.fillStyle = ac;
    ctx.globalAlpha = 0.6;
    ctx.beginPath();
    const rs = [15, 10, 14, 11, 15, 9];
    for (let i = 0; i < 6; i++) {
      const a = -Math.PI / 2 + (i * Math.PI) / 3;
      const x = Math.cos(a) * rs[i], y = Math.sin(a) * rs[i];
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.closePath();
    ctx.fill();
    ctx.globalAlpha = 1;
  } else if (icon === 'crown') {
    ctx.fillStyle = fg;
    ctx.beginPath();
    ctx.moveTo(-15, 10);
    ctx.lineTo(-17, -7);
    ctx.lineTo(-7, 1);
    ctx.lineTo(0, -13);
    ctx.lineTo(7, 1);
    ctx.lineTo(17, -7);
    ctx.lineTo(15, 10);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = ac;
    ctx.fillRect(-15, 12, 30, 3);
  } else {
    // spark
    ctx.fillStyle = ac;
    ctx.beginPath();
    ctx.moveTo(0, -17);
    ctx.quadraticCurveTo(2, -2, 17, 0);
    ctx.quadraticCurveTo(2, 2, 0, 17);
    ctx.quadraticCurveTo(-2, 2, -17, 0);
    ctx.quadraticCurveTo(-2, -2, 0, -17);
    ctx.fill();
  }
  ctx.restore();
}

export const photoMode = new PhotoModeManager();
