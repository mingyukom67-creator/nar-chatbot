// 나르챗봇 검색·질문 해석·답변(파이썬 chatbot/search.py·agent.py 를 Cloudflare Functions 용으로 옮김).
// 가게 데이터는 build_cf.py 가 만든 data.js(공통 매장표 20261201 + 사진 근거 + 네이버 정보)에서 읽는다.
import { STORES, SIGUNGU, DONGS, META } from './data.js';

export const CATEGORIES = ['피자', '치킨', '마라탕', '족발·보쌈', '찜·탕', '중식', '일식', '분식', '카페·디저트', '햄버거', '고기·구이', '회·해산물',
  '샐러드·건강식', '양식', '아시안', '한식', '야식·주점', '기타'];
export const ASPECTS = { '종합': 'score', '맛': '맛', '서비스': '서비스', '가격': '가격', '분위기': '분위기', '재방문': '재방문', '추천': '추천', '리뷰수': 'n_reviews' };
export const TOPPING_KO = { pepperoni: '페퍼로니', olive: '올리브', mushroom: '버섯', pepper: '피망', onion: '양파', ham: '햄', corn: '옥수수' };
export const STYLES = ['토핑푸짐', '포테이토', '고구마', '불고기', '하와이안', '콤비네이션', '마르게리타', '쉬림프', '베이컨', '고르곤졸라', '시카고', '치즈', '바베큐',
  '핫치킨', '트러플', '얇은 도우', '두꺼운 도우'];
const MIN_TEXT = 10;
const SCOPE = '천안·아산';
export { META };

// ---------- 지역 ----------
const stripSfx = s => s.replace(/\d*[동읍면가리]$/, '');
export function resolveRegion(text) {
  const out = { sigungu: null, dong: null };
  if (!text) return out;
  let t = String(text).trim();
  for (const g of SIGUNGU) if (g.includes(' ') && t.includes(g)) { out.sigungu = g; t = t.replace(g, ' '); break; }
  for (const tok of t.split(/[\s,]+/).filter(Boolean)) {
    const w = tok.replace(/[?!.,~]+$/, '').replace(/(에서는|에서도|에서|에는|에도|에|쪽|근처|부근|역|인데|이야|사는데|은|는)$/, '');
    if (out.sigungu && !out.sigungu.includes(' ')) {      // '천안' 다음 '동남구' → 천안시 동남구
      const sub = SIGUNGU.find(g => g.startsWith(out.sigungu + ' ') && (g.split(' ')[1] === w || g.split(' ')[1].replace(/구$/, '') === w));
      if (sub) { out.sigungu = sub; continue; }
    }
    if (!out.sigungu) {
      const hit = SIGUNGU.find(g => g === w || g.split(' ').pop() === w || g.split(' ').pop().replace(/[시군구]$/, '') === w);
      if (hit) { out.sigungu = hit; continue; }
      const city = SIGUNGU.map(g => g.split(' ')[0]).find(c => c === w || c.replace(/시$/, '') === w);
      if (city) { out.sigungu = city; continue; }
    }
    if (!out.dong && w.length >= 2) {
      const hit = DONGS.find(d => d === w || (stripSfx(d) === stripSfx(w) && stripSfx(w).length >= 2));
      if (hit) out.dong = hit;
    }
  }
  if (out.dong && !out.sigungu) {
    const sg = [...new Set(STORES.filter(s => s.dong === out.dong).map(s => s.sigungu))];
    if (sg.length === 1) out.sigungu = sg[0];
  }
  return out;
}
const regionLabel = r => [r.sigungu, r.dong].filter(Boolean).join(' ');
// 천안·아산 밖 지명(범위 밖 안내용)
const OTHER_PLACES = /(서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|제주|강남|홍대|신촌|잠실|분당|판교|수원|용인|성남|평택|청주|세종시|전주|해운대|서면|일산|부천|안산|안양|화성|오송|공주|당진|서산|논산|보령|홍성|예산)/;
export function outOfScope(text) {
  if (!text || !String(text).trim()) return false;
  const t = String(text);
  if (/천안|아산/.test(t)) return false;
  const r = resolveRegion(t);
  return !(r.sigungu || r.dong);
}

// ---------- 검색 ----------
const scoreOf = s => (s.total_text != null ? s.total_text : s.total_score);
function card(k, s, extra = {}) {
  const r1 = x => (x == null ? null : Math.round(x));
  return {
    rank: k, store_key: s.key, name: s.name, address: s.address, category: s.category, lat: s.lat, lng: s.lng,
    score: scoreOf(s) == null ? null : Math.round(scoreOf(s) * 10) / 10,
    aspects: { '맛': r1(s['맛']), '서비스': r1(s['서비스']), '가격': r1(s['가격']), '분위기': r1(s['분위기']), '재방문': r1(s['재방문']), '추천': r1(s['추천']) },
    n_reviews: s.n_reviews, avg_rating5: s.avg_rating5, event_pct: Math.round(1000 * (s.event_share || 0)) / 10,
    platforms: s.platforms, kakao_url: s.kakao_url, naver_url: s.naver_url, phone: s.phone, naver_keywords: s.top_keywords,
    pizza_menus: s.pizza_menus, delivery_only: s.delivery_only, mentions: null, ...extra,
  };
}
export function searchStores(cond, limit = 5) {
  if (outOfScope(cond.region)) return { region: cond.region, out_of_scope: SCOPE, n_match: 0, results: [], sort: cond.sort || '종합' };
  const reg = resolveRegion(cond.region);
  let cat = CATEGORIES.includes(cond.category) ? cond.category : null;
  const kw = (cond.keyword || '').trim() || null;
  const want = (cond.toppings_want || []).filter(t => TOPPING_KO[t]);
  const avoid = (cond.toppings_avoid || []).filter(t => TOPPING_KO[t] && !want.includes(t));
  const styles0 = (cond.pizza_style || []).filter(s => STYLES.includes(s));
  // 사진 모델로 확인할 수 있는 종류만 토핑 순위에 쓰고, 나머지(치즈·콤비네이션 등)는 '근거 없음'으로 알리고 종합점수로 고른다
  const PHOTO_STYLES = ['불고기', '쉬림프', '포테이토', '고구마', '베이컨', '하와이안'];
  // 사진으로 못 보는 '양' 조건(치즈 많이, 토핑 푸짐)은 리뷰 글 언급으로 판단(step11_text_attrs.py)
  const TEXT_STYLES = ['치즈', '토핑푸짐'];
  const styles = styles0.filter(s => PHOTO_STYLES.includes(s)), tstyles = styles0.filter(s => TEXT_STYLES.includes(s));
  const unsupported = styles0.filter(s => !PHOTO_STYLES.includes(s) && !TEXT_STYLES.includes(s));
  const pizza = !!(want.length || avoid.length || styles0.length) || cat === '피자';
  if (pizza) cat = '피자';
  const deliv = cond.delivery_only ? 1 : 0;
  let rows = STORES.filter(s => {
    if (reg.sigungu && !(s.sigungu === reg.sigungu || (s.sigungu || '').startsWith(reg.sigungu + ' '))) return false;
    if (reg.dong && s.dong !== reg.dong) return false;
    if (pizza ? !s.is_pizza : (cat && s.category !== cat)) return false;
    if (kw && !(pizza && /^(피자|pizza)$/.test(kw)) && kw !== cat && !s.name.replace(/\s/g, '').includes(kw.replace(/\s/g, ''))) return false;
    if (cond.exclude_event && (s.event_share || 0) >= 0.1) return false;
    if ((s.delivery_only ? 1 : 0) !== deliv) return false;
    if (s.n_text < MIN_TEXT && s.n_reviews < MIN_TEXT) return false;
    return true;
  });
  let n_match = rows.length;
  const items = [...want, ...avoid, ...styles];
  const sort = ASPECTS[cond.sort] ? cond.sort : '종합';
  const extra = new Map();
  if (pizza && items.length) {
    // 토핑 근거 = 리뷰 글·주문 메뉴로 보정한 사진 판정(사진이 적은 가게가 우연히 1위가 되지 않게 +3장 보정)
    rows = rows.filter(s => s.photo && s.photo.n >= 3);
    const pv = (s, i) => ((s.photo.items[i] || [0])[0]) / (s.photo.n + 3);
    // 2026-12-02 개편: '올리브 빼고 양파 많은'처럼 물으면
    //  ① 뺄 토핑이 피자 사진의 10% 이상 보이는 가게는 뺀다(남는 가게가 3곳 미만이면 기준을 20%로 완화)
    //  ② 원하는 토핑은 사진의 15% 이상 보이는 가게만 남긴다(3곳 미만이면 5%까지 완화)
    //  ③ 남은 가게는 종합점수 + 토핑 비율 가산(원하는 토핑 비율×60, 뺄 토핑 비율×100 감점)으로 정렬 → 토핑만 맞고 점수가 낮은 가게가 1위가 되지 않게
    const wantI = [...want, ...styles];
    const wShare = s => wantI.length ? wantI.map(i => pv(s, i)).reduce((a, x) => a + x, 0) / wantI.length : 0;
    const aShare = s => avoid.length ? Math.max(...avoid.map(i => pv(s, i))) : 0;
    const fit = s => wShare(s) - aShare(s);
    rows.forEach(s => {
      const ph = {};
      for (const i of items) {
        const [n, a, d, k] = s.photo.items[i] || [0, 0, 0, 0];
        const note = [a ? `리뷰로 보강 ${a}` : '', k ? `사진 분류기 ${k}` : '', d ? `리뷰로 정정 ${d}` : ''].filter(Boolean).join(', ');
        ph[TOPPING_KO[i] || i] = `${n}/${s.photo.n}장` + (note ? `(${note})` : '');
      }
      extra.set(s.key, { photo: ph, _fit: fit(s) });
    });
    const relax = (list, tests) => { for (const t of tests) { const r = list.filter(t); if (r.length >= 3) return r; } return list.filter(tests[tests.length - 1]); };
    if (avoid.length) rows = relax(rows, [s => aShare(s) < 0.1, s => aShare(s) < 0.2, s => aShare(s) < 0.35]);
    if (wantI.length) rows = relax(rows, [s => wShare(s) >= 0.15, s => wShare(s) >= 0.05, s => wShare(s) > 0]);
    const key = s => (scoreOf(s) || 0) + 60 * wShare(s) - 100 * aShare(s);
    rows.sort((x, y) => key(y) - key(x) || y.n_reviews - x.n_reviews);
    n_match = rows.length;
  }
  if (pizza && tstyles.length) {
    // 리뷰 글 근거: (많다 언급 - 2×적다 언급) / (리뷰 수 + 10). 많다는 언급이 한 번도 없는 가게는 뺀다.
    const tv = s => tstyles.reduce((a, st) => { const [p, n, t] = (s.text || {})[st] || [0, 0, s.n_text || 0]; return a + (p - 2 * n) / ((t || 0) + 10); }, 0) / tstyles.length;
    rows = rows.filter(s => tstyles.every(st => ((s.text || {})[st] || [0])[0] > 0));
    n_match = rows.length;   // '치즈 많다'는 리뷰가 있는 가게 수
    rows.forEach(s => {
      const e = extra.get(s.key) || { _fit: 0 };
      e.review_evidence = Object.fromEntries(tstyles.map(st => { const [p, n] = (s.text || {})[st] || [0, 0]; return [STYLE_LABEL[st] || st, `많다는 리뷰 ${p}개` + (n ? `, 적다는 리뷰 ${n}개` : '')]; }));
      e._tfit = tv(s); extra.set(s.key, e);
    });
    const key = s => { const e = extra.get(s.key); return (e._fit || 0) * 100 + e._tfit * 300 + (scoreOf(s) || 0) / 20; };
    rows.sort((x, y) => key(y) - key(x) || y.n_reviews - x.n_reviews);
  } else if (pizza && items.length) {
    // 위에서 이미 사진 근거로 정렬함
  } else {
    const col = ASPECTS[sort];
    const v = s => (col === 'score' ? scoreOf(s) : s[col]);
    rows.sort((x, y) => ((v(y) ?? -1) - (v(x) ?? -1)) || y.n_reviews - x.n_reviews);
  }
  const results = rows.slice(0, limit).map((s, i) => { const e = { ...(extra.get(s.key) || {}) }; delete e._fit; delete e._tfit; return card(i + 1, s, e); });
  return { region: regionLabel(reg) || null, category: cat, keyword: kw, sort, toppings_want: want.map(t => TOPPING_KO[t]),
    toppings_avoid: avoid.map(t => TOPPING_KO[t]), pizza_style: [...styles, ...tstyles.map(st => STYLE_LABEL[st] || st)], unsupported, exclude_event: !!cond.exclude_event, delivery_only: !!deliv, n_match, results };
}
export const STYLE_LABEL = { '치즈': '치즈 많은', '토핑푸짐': '토핑 푸짐한' };
const norm = s => String(s || '').replace(/[\s\-·_()]/g, '');
export function storeInfo(name) {
  const n = norm(name);
  if (!n) return { results: [] };
  const rows = STORES.filter(s => norm(s.name).includes(n)).sort((a, b) => b.n_reviews - a.n_reviews).slice(0, 3);
  return { query_name: name, results: rows.map((s, i) => card(i + 1, s)) };
}

// ---------- 규칙 해석기 ----------
const TOPPING_RE = { pepperoni: /페퍼로니|페파로니|페페로니|살라미/g, olive: /올리브/g, mushroom: /버섯|머쉬룸/g, pepper: /피망|파프리카/g,
  onion: /양파|어니언/g, ham: /햄(?!버거)/g, corn: /옥수수|스위트콘/g };
const STYLE_SYN = [['쉬림프', /새우|슈림프|쉬림프|shrimp/], ['포테이토', /감자|포테이토|웨지/], ['고구마', /고구마|스위트 ?포테이토/], ['하와이안', /파인애플|하와이안/],
  ['불고기', /불고기/], ['베이컨', /베이컨/], ['치즈', /치즈/]];
const ABSENT = /빼고|빼 ?주|뺀|빼|빠진|빠지|없이|없는|말고|제외|싫|극혐|별로|안 ?들어간|못 ?먹|안 ?먹|알레르기|안 ?좋아/;
const CAT_RE = [['피자', /피자/], ['치킨', /치킨|통닭/], ['마라탕', /마라/], ['족발·보쌈', /족발|보쌈/], ['찜·탕', /찜닭|아구찜|곱도리|감자탕/],
  ['중식', /중식|짜장|짬뽕|중국집/], ['일식', /일식|초밥|스시|돈까스|라멘|우동/], ['분식', /분식|떡볶이|김밥/], ['카페·디저트', /카페|커피|디저트|빵|케이크/],
  ['햄버거', /햄버거|버거/], ['고기·구이', /고기|삼겹|갈비|곱창|막창/], ['양식', /파스타|스테이크|양식/], ['한식', /한식|국밥|찌개|백반|냉면/], ['야식·주점', /야식|술안주|포차/]];
const SORT_RE = [['가격', /가성비|저렴|싼|가격|양 ?많/], ['서비스', /친절|서비스/], ['분위기', /분위기|포장|위생|깔끔/], ['재방문', /재주문|또 시[키켜]|재방문|단골/],
  ['리뷰수', /(?<!광고 |이벤트 |광고|이벤트)리뷰 ?(가 )?많|인기/], ['맛', /맛있|맛집|잘하는|잘 하는|맛/]];
export const KEYS = ['intent', 'region', 'category', 'keyword', 'store_name', 'toppings_want', 'toppings_avoid', 'pizza_style', 'sort', 'exclude_event', 'delivery_only'];

export function ruleParse(text) {
  const t = String(text || '').toLowerCase();
  const c = { intent: 'other', region: null, category: null, keyword: null, store_name: null, toppings_want: [], toppings_avoid: [], pizza_style: [],
    sort: '종합', exclude_event: /이벤트|광고|진짜 리뷰|찐리뷰/.test(t),
    delivery_only: /배달 ?전문|배달만|매장 ?없는/.test(t) && !/배달 ?전문점? ?(은|는)? ?(말고|빼고|제외)|매장 ?있는/.test(t) };
  c.not_delivery = /배달 ?전문점? ?(은|는)? ?(말고|빼고|제외)|매장 ?있는/.test(t);
  const hits = [];
  for (const [k, re] of Object.entries(TOPPING_RE)) for (const m of t.matchAll(re)) hits.push([m.index, m.index + m[0].length, k]);
  hits.sort((a, b) => a[0] - b[0]);
  const sides = hits.map(([s, e], i) => ABSENT.test(i + 1 < hits.length ? t.slice(e, hits[i + 1][0]) : t.slice(e)));
  for (let i = hits.length - 2; i >= 0; i--) {
    const seg = t.slice(hits[i][1], hits[i + 1][0]);
    if (/^\s*(이랑|랑|와|과|하고|및|그리고|,|·|\/)?\s*$/.test(seg)) sides[i] = sides[i + 1];
  }
  hits.forEach(([s, e, k], i) => { const side = sides[i] ? c.toppings_avoid : c.toppings_want; if (!side.includes(k)) side.push(k); });
  c.toppings_want = c.toppings_want.filter(k => !c.toppings_avoid.includes(k));
  c.pizza_style = STYLES.filter(s => t.includes(s) && !ABSENT.test(t.slice(t.indexOf(s) + s.length, t.indexOf(s) + s.length + 8)));
  // AI 해석기를 못 쓸 때도 흔한 말을 알아듣게(새우→쉬림프, 감자→포테이토 등). 빼 달라는 말이 붙으면 넣지 않는다.
  for (const [st, re] of STYLE_SYN) {
    const m = t.match(re);
    if (m && !c.pizza_style.includes(st) && !ABSENT.test(t.slice(m.index + m[0].length, m.index + m[0].length + 8))) c.pizza_style.push(st);
  }
  if (/토핑[이가은도을]?\s?(정말|진짜|엄청|완전|아주|많이|꽉)?\s?(많|듬뿍|푸짐|가득|넉넉|풍성|실한|팍팍|아낌없)/.test(t)) c.pizza_style.push('토핑푸짐');
  c.category = (CAT_RE.find(([, re]) => re.test(t)) || [null])[0];
  if (c.toppings_want.length || c.toppings_avoid.length || c.pizza_style.length) c.category = '피자';
  c.sort = (SORT_RE.find(([, re]) => re.test(t)) || ['종합'])[0];
  const reg = resolveRegion(text);
  c.region = regionLabel(reg) || null;
  if (!c.region) {     // 천안·아산 밖 지명(예: 강남)도 '범위 밖' 안내를 위해 남긴다
    const m = t.match(OTHER_PLACES);
    if (m) c.region = m[1];
  }
  // 가게 이름이 들어 있으면 그 가게 정보 질문
  const nt = norm(t);
  const st = STORES.filter(s => { const core = norm(s.name).toLowerCase().replace(/(천안|아산)?[가-힣a-z0-9]{0,6}점$/, ''); return core.length >= 4 && nt.includes(core); })
    .sort((a, b) => norm(b.name).length - norm(a.name).length)[0];
  if (st && !c.toppings_want.length && !c.pizza_style.length) { c.intent = 'store'; c.store_name = st.name.replace(/\s.*$/, ''); return c; }
  c.cue = !!(c.category || c.region || c.toppings_want.length || c.toppings_avoid.length || c.pizza_style.length || c.delivery_only || c.exclude_event || c.sort !== '종합');
  c.intent = (c.category || c.region || c.toppings_want.length || c.toppings_avoid.length || c.delivery_only) ? 'search' : 'other';
  return c;
}

// AI 사용량 아끼기(2026-12-02): 질문의 모든 낱말을 규칙이 알아들었으면 AI 해석을 건너뛴다.
// 모르는 낱말이 하나라도 있거나, 질문이 길거나(40자 넘음), 규칙이 아무 조건도 못 찾았으면 AI에 맡긴다.
const FILLER = /^(피자집?|피자가게|가게|맛집|집|곳|데|추천|추천해|추천해줘|추천좀|알려|알려줘|알려주세요|해줘|해주세요|줘|주세요|좀|찾아|찾아줘|먹고|먹고싶어|먹고싶다|싶어|싶다|싶은데|어디|어디야|어디있어|있어|있나|있는|없어|많은|많이|많고|듬뿍|들어간|들어있는|올라간|올린|위주|위주로|정말|진짜|제일|가장|좋은|잘하는|맛있는|주변|근처|동네|쪽|요즘|오늘|지금|배달|시켜|시킬|주문|할|만한|곳은|데는|거|것|뭐|뭐가|좋아|좋을까|있을까|중에|중|에서|그리고|또|다른|한|토핑|토핑이|피자는|피자로|피자를|피자가)$/;
export function ruleConfident(question, c) {
  const q = String(question || '').trim();
  if (!c || q.length > 40) return false;
  if (c.intent === 'store') return true;
  if (c.intent !== 'search') return false;
  const allRe = [...Object.values(TOPPING_RE), ...STYLE_SYN.map(x => x[1]), ...CAT_RE.map(x => x[1]), ...SORT_RE.map(x => x[1]), ABSENT,
    /이벤트|광고|찐리뷰|배달 ?전문|매장/];
  for (const tok of q.toLowerCase().split(/[\s,.?!~]+/).filter(Boolean)) {
    const w = tok.replace(/(에서는|에서도|에서|에는|에도|에|으로|로|은|는|이|가|을|를|도|랑|이랑|하고|와|과|요|야)$/, '');
    if (!w || FILLER.test(tok) || FILLER.test(w)) continue;
    if (STYLES.some(s => w.includes(s))) continue;
    if (allRe.some(re => { re.lastIndex = 0; return re.test(w); })) continue;
    const r = resolveRegion(w); if (r.sigungu || r.dong) continue;
    return false;                                   // 규칙이 모르는 낱말
  }
  return true;
}

export function mergeHistory(c, question, prev) {
  if (!prev || !c.cue || c.intent === 'store') return c;     // 인사·잡담이나 가게 이름 질문은 이전 조건을 잇지 않는다
  const rp = c;
  if (!(rp.toppings_want.length || rp.pizza_style.length) && rp.toppings_avoid.length) {
    c.toppings_want = (prev.toppings_want || []).filter(t => !rp.toppings_avoid.includes(t));
    c.pizza_style = prev.pizza_style || [];
  }
  if (!c.toppings_want.length && !c.toppings_avoid.length && !c.pizza_style.length && !c.category) {   // '아산에서는?'처럼 지역만 바꾸면 이전 토핑·종류 조건을 그대로
    c.toppings_want = prev.toppings_want || []; c.toppings_avoid = prev.toppings_avoid || []; c.pizza_style = prev.pizza_style || [];
    if (c.sort === '종합' && prev.sort) c.sort = prev.sort;
    if (prev.exclude_event) c.exclude_event = true;
  }
  if (!c.region && prev.region) c.region = prev.region;
  if (!c.category && prev.category && c.intent !== 'store') c.category = prev.category;
  if (c.intent === 'other' && (c.toppings_avoid.length || c.region || c.category)) c.intent = 'search';
  return c;
}

// ---------- 답변 ----------
export function toolText(tool) {
  const head = [];
  for (const [k, lab] of [['region', '지역'], ['category', '분류'], ['keyword', '메뉴'], ['sort', '정렬']]) if (tool[k]) head.push(`${lab}=${tool[k]}`);
  if ((tool.toppings_want || []).length) head.push('원하는 토핑=' + tool.toppings_want.join(','));
  if ((tool.toppings_avoid || []).length) head.push('뺄 토핑=' + tool.toppings_avoid.join(','));
  if ((tool.pizza_style || []).length) head.push('피자 종류=' + tool.pizza_style.join(','));
  if (tool.exclude_event) head.push('이벤트 리뷰 많은 곳 제외');
  if (tool.delivery_only) head.push('배달전문점(네이버 지도에 매장 없음)만');
  const lines = ['조건: ' + (head.join(', ') || '없음') + (tool.n_match != null ? ` / 조건에 맞는 가게 ${tool.n_match}곳` : '')];
  for (const r of tool.results || []) {
    const a = r.aspects;
    let s = `${r.rank}. ${r.name} | ${r.address} | 종합 ${r.score}점 | 맛 ${a['맛']} 서비스 ${a['서비스']} 가격 ${a['가격']} 분위기 ${a['분위기']}` +
      ` | 리뷰 ${r.n_reviews}개 | 별점 ${r.avg_rating5 == null ? '-' : Math.round(r.avg_rating5 * 100) / 100} | 이벤트 리뷰 ${r.event_pct}%(${r.event_pct < 10 ? '적음: 리뷰 믿을 만함' : r.event_pct >= 30 ? '많음: 점수 감안 필요' : '보통'})`;
    if (r.photo) s += ' | 사진 모델 추정 ' + Object.entries(r.photo).map(([k, v]) => `${k} ${v}`).join(', ');
    if (r.review_evidence) s += ' | 리뷰 글 근거 ' + Object.entries(r.review_evidence).map(([k, v]) => `${k}: ${v}`).join(', ');
    if (r.naver_keywords) s += ` | 네이버 키워드 ${r.naver_keywords}`;
    lines.push(s);
  }
  if ((tool.unsupported || []).length) lines.push(`사진·리뷰 근거가 없는 조건(종합점수로 골랐음): ${tool.unsupported.join(', ')}`);
  if (tool.out_of_scope) lines.push(`범위 밖: '${tool.region}' 지역은 다루지 않음(지금은 ${tool.out_of_scope} 가게만 있음)`);
  else if (!(tool.results || []).length) lines.push('결과 없음');
  return lines.join('\n');
}
// AI 답변을 못 쓸 때(하루 무료 사용량 소진·근거 검사 실패) 나가는 정형 답변. 질문 조건을 문장으로 다시 말해 주고 근거를 풀어 쓴다.
const josa = (w, a, b) => { const c = (w || '').charCodeAt(w.length - 1) - 0xac00; return c >= 0 && c <= 11171 && c % 28 ? a : b; };
export function templateAnswer(tool) {
  if (tool.out_of_scope) return `지금은 ${tool.out_of_scope} 가게만 찾을 수 있어요. '${tool.region}' 대신 천안·아산의 동네(예: 불당동, 두정동, 배방)로 물어봐 주세요.`;
  const rs = tool.results || [];
  if (!rs.length) return '조건에 맞는 가게를 찾지 못했어요. 지역을 넓히거나 조건을 줄여서 다시 물어봐 주세요.';
  if (tool.query_name) {
    return [`'${tool.query_name}' 가게 정보예요.`, ...rs.slice(0, 3).map(r => `${r.rank}. ${r.name} — 종합 ${r.score}점, 리뷰 ${Number(r.n_reviews).toLocaleString()}개`)].join('\n');
  }
  const want = tool.toppings_want || [], avoid = tool.toppings_avoid || [], styles = tool.pizza_style || [];
  const parts = [];
  if (tool.region) parts.push(tool.region.replace(/^(천안시|아산시) (동남구|서북구) /, '') + (want.length || avoid.length || styles.length ? '에서' : ''));
  if (avoid.length) parts.push(want.length || styles.length ? `${avoid.join('·')}${josa(avoid[avoid.length - 1], '은', '는')} 빼고` : `${avoid.join('·')}${josa(avoid[avoid.length - 1], '이', '가')} 거의 안 들어간`);
  if (want.length) parts.push(`${want.join('·')}${josa(want[want.length - 1], '이', '가')} 많이 들어간`);
  if (styles.length) parts.push(styles.join('·') + ' 피자를 파는');
  parts.push(tool.category === '피자' || want.length || avoid.length || styles.length ? '피자집' : (tool.category || '가게'));
  const how = want.length || avoid.length || styles.length ? '조건에 잘 맞으면서 종합점수가 높은 순으로' : tool.sort && tool.sort !== '종합' ? `${tool.sort} 점수가 높은 순으로` : '종합점수가 높은 순으로';
  const out = [`${parts.join(' ')}${tool.n_match != null ? ` ${tool.n_match}곳 중에서` : '을'} ${how} 골랐어요.` + (tool.delivery_only ? ' (배달전문점만)' : '') + (tool.exclude_event ? ' (이벤트 리뷰 많은 곳 제외)' : '')];
  if ((tool.unsupported || []).length) out.push(`${tool.unsupported.join(', ')} 조건은 판단할 근거가 없어서 반영하지 못했어요.`);
  for (const r of rs.slice(0, 3)) {
    let s = `${r.rank}. ${r.name} (종합 ${r.score}점, 리뷰 ${Number(r.n_reviews).toLocaleString()}개)`;
    const ev = [];
    if (r.photo) {
      const ent = Object.entries(r.photo), m = String(ent[0][1]).match(/\/(\d+)장/);
      ev.push(`피자 사진 ${m ? m[1] : '?'}장 중 ` + ent.map(([k, v]) => `${k} ${String(v).split('/')[0]}장`).join(', '));
    }
    if (r.review_evidence) ev.push(Object.entries(r.review_evidence).map(([k, v]) => `${k} 피자라는 근거로 ${v}`).join(', '));
    if (!ev.length && r.aspects) {   // 토핑 조건이 없으면 점수 근거(리뷰에서 그 항목을 언급한 평균)를 보여 준다
      const a = r.aspects, k = tool.sort && tool.sort !== '종합' && a[tool.sort] != null ? [tool.sort] : [];
      ev.push([...new Set([...k, '맛', '재방문', '가격'])].filter(x => a[x] != null).map(x => `${x} ${a[x]}점`).join(', '));
    }
    if (ev.length) s += ' — ' + ev.join(' / ');
    out.push(s);
  }
  return out.join('\n');
}
export function describeCond(c) {
  const p = [c.region, c.category, c.keyword];
  if ((c.toppings_want || []).length) p.push(c.toppings_want.map(t => TOPPING_KO[t] || t).join(', ') + ' 들어간');
  if ((c.toppings_avoid || []).length) p.push(c.toppings_avoid.map(t => TOPPING_KO[t] || t).join(', ') + ' 빼고');
  if ((c.pizza_style || []).length) p.push(c.pizza_style.map(x => STYLE_LABEL[x] || x).join(', '));
  if (c.sort && c.sort !== '종합') p.push(`${c.sort} 좋은 순`);
  if (c.exclude_event) p.push('이벤트 리뷰 많은 곳 제외');
  if (c.delivery_only) p.push('배달전문점');
  return p.filter(Boolean).join(' ') + ' 가게 추천';
}
const ALL_NAMES = STORES.map(s => s.name).filter(n => n && n.length >= 4);
function numbersIn(obj) {
  const nums = new Set((JSON.stringify(obj).match(/\d+(?:\.\d+)?/g) || []));
  for (const n of [...nums]) if (n.includes('.')) { const f = parseFloat(n); nums.add(n.split('.')[0]); nums.add(String(Math.round(f))); nums.add(f.toFixed(1)); nums.add(f.toFixed(2)); }
  return nums;
}
export function guard(answer, tool) {
  const probs = [];
  if (!answer || !answer.trim()) return ['빈 답변'];
  const known = new Set((tool.results || []).map(r => norm(r.name)));
  for (const n of ALL_NAMES) if (answer.includes(n) && ![...known].some(k => k.includes(norm(n)))) { probs.push('결과에 없는 가게: ' + n); if (probs.length > 3) break; }
  const ok = numbersIn(tool); for (let i = 0; i <= 10; i++) ok.add(String(i)); ok.add('30'); ok.add('100');
  for (const n of answer.replace(/,/g, '').match(/\d+(?:\.\d+)?/g) || []) if (!ok.has(n)) probs.push('결과에 없는 숫자: ' + n);
  if (/https?:\/\/|[A-Za-z]{14,}/.test(answer)) probs.push('형식 이상');
  return probs;
}
export const ANSWER_SYSTEM = `너는 천안·아산 배달 맛집 추천 도우미 '나르챗봇'이다. 아래 [검색 결과]에 있는 가게 이름과 숫자만 써서 한국어로 3~5문장 답한다.
- 결과에 없는 가게·숫자·메뉴·가격을 지어내지 않는다. 근거 없는 묘사('신선한', '유명한' 등)는 쓰지 않는다.
- 점수는 리뷰로 계산한 0~100점 종합점수이고, 맛·서비스·가격 등은 그 항목을 언급한 리뷰의 평균 점수다.
- 피자 토핑 근거는 '사진 모델 추정'(피자 사진 중 그 토핑이 보인 장수, 리뷰 글·주문 메뉴로 보정)이고, 치즈 양·토핑 양은 '리뷰 글 근거'(많다/적다고 쓴 리뷰 수)다.
- '이벤트 리뷰'는 리뷰 이벤트로 쓴 리뷰다. 비율이 낮을수록 믿을 만하고, 30% 이상이면 점수를 감안하라고 알려 준다.
- 1~2곳을 골라 왜 좋은지 짧게 설명한다. 목록 기호나 표 없이 자연스러운 한국어 문장으로만 쓴다. 영어를 쓰지 않는다.`;
