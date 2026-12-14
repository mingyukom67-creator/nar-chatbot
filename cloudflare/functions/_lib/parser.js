// AI 질문 파서: 자유로운 말투를 검색 조건 JSON 으로 바꾼다(Workers AI). 결과는 normalizeCond 로 검증하고, 규칙 해석(ruleParse)과 합친다.
// AI 가 없거나 실패하면 규칙 해석만 쓴다.
import { CATEGORIES, ASPECTS, TOPPING_KO, STYLES, ruleParse, mergeHistory, resolveRegion, ruleConfident } from './core.js';

export const PARSE_SYSTEM = `너는 천안·아산 배달 맛집 추천 챗봇 '나르챗봇'의 '조건 추출기'다. 사용자 말을 아래 JSON 하나로만 바꿔라. 설명·코드블록 없이 JSON만 출력한다.
{"intent":"search|store|other","region":지역 또는 null,"category":분류 또는 null,"keyword":메뉴 낱말 또는 null,"store_name":가게 이름 또는 null,
 "toppings_want":[],"toppings_avoid":[],"pizza_style":[],"sort":"종합|맛|서비스|가격|분위기|재방문|추천|리뷰수","exclude_event":false,"delivery_only":false}
규칙:
- intent: 가게 추천·찾기=search, 특정 가게 이름을 대며 어떤지 묻기=store, 인사·잡담·날씨 등=other
- region: 사용자가 말한 지역 그대로(예: "불당동", "두정동", "천안 서북구", "아산", "배방", "탕정", "강남"). 지역 말이 없으면 null
- category는 다음 중 하나만: ${CATEGORIES.join(', ')}. 피자 이야기면 "피자"
- keyword: 분류에 없는 구체적 메뉴(예: 곱창, 쌀국수). 분류나 피자 종류로 충분하면 null
- '극혐', '별로', '알레르기', '못 먹어'도 빼 달라는 뜻이다
- 피자 토핑은 영어 키만: pepperoni=페퍼로니·살라미, olive=올리브, mushroom=버섯, pepper=피망·파프리카, onion=양파, ham=햄, corn=옥수수. 원하면 toppings_want, 빼달라·싫다·못 먹는다면 toppings_avoid
- pizza_style: ${STYLES.join(', ')} 중에서만(새우→쉬림프, 감자→포테이토, 파인애플→하와이안, 치즈 많이·치즈 듬뿍→치즈, 토핑 많이·토핑 푸짐→토핑푸짐)
- sort: 맛있는·맛집·잘하는=맛, 친절=서비스, 가성비·저렴·양 많은=가격, 깔끔·포장·위생=분위기, 또 시킬·단골=재방문, 리뷰 많은·인기=리뷰수, 그 밖=종합
- exclude_event: 리뷰 이벤트·광고 리뷰를 빼 달라거나 '진짜 리뷰'를 원하면 true
- delivery_only: 배달만 하는 가게·배달전문점·매장 없는 가게를 원하면 true. '배달전문점 말고', '매장 있는'이면 false
- '광고 리뷰 많은 데는 빼고'는 exclude_event=true 이고 sort 는 바꾸지 않는다
예시:
사용자: 오늘 야근인데 두정동에서 시킬 만한 피자 있어?
{"intent":"search","region":"두정동","category":"피자","keyword":null,"store_name":null,"toppings_want":[],"toppings_avoid":[],"pizza_style":[],"sort":"종합","exclude_event":false,"delivery_only":false}
사용자: 버섯은 못 먹는데 페퍼로니 듬뿍 올라간 거 쌍용동에
{"intent":"search","region":"쌍용동","category":"피자","keyword":null,"store_name":null,"toppings_want":["pepperoni"],"toppings_avoid":["mushroom"],"pizza_style":[],"sort":"종합","exclude_event":false,"delivery_only":false}
사용자: 새우 올라간 피자 양 많고 싼 데 배방 쪽
{"intent":"search","region":"배방","category":"피자","keyword":null,"store_name":null,"toppings_want":[],"toppings_avoid":[],"pizza_style":["쉬림프"],"sort":"가격","exclude_event":false,"delivery_only":false}
사용자: 프레드피자 리뷰 괜찮아?
{"intent":"store","region":null,"category":null,"keyword":null,"store_name":"프레드피자","toppings_want":[],"toppings_avoid":[],"pizza_style":[],"sort":"종합","exclude_event":false,"delivery_only":false}`;

export function extractJson(text) {
  const t = String(text || '').replace(/```(?:json)?/g, '');
  let i = t.indexOf('{');
  while (i >= 0) {
    let depth = 0;
    for (let j = i; j < t.length; j++) {
      if (t[j] === '{') depth++;
      else if (t[j] === '}' && --depth === 0) { try { return JSON.parse(t.slice(i, j + 1)); } catch { break; } }
    }
    i = t.indexOf('{', i + 1);
  }
  return null;
}

const KO2KEY = Object.fromEntries(Object.entries(TOPPING_KO).map(([k, v]) => [v, k]));
const STYLE_ALIAS = { '새우': '쉬림프', '감자': '포테이토', '파인애플': '하와이안', '치즈 많은': '치즈', '치즈 많이': '치즈', '치즈많이': '치즈', '토핑 많은': '토핑푸짐', '토핑 많이': '토핑푸짐', '토핑 푸짐': '토핑푸짐', '씬': '얇은 도우' };
export function normalizeCond(o) {
  if (!o || typeof o !== 'object') return null;
  const str = v => (v == null || v === '' || v === 'null' ? null : String(v).trim() || null);
  const arr = v => (Array.isArray(v) ? v.map(String) : (typeof v === 'string' && v ? [v] : []));
  const c = { intent: ['search', 'store', 'other'].includes(o.intent) ? o.intent : null, region: str(o.region), category: str(o.category), keyword: str(o.keyword),
    store_name: str(o.store_name), toppings_want: [], toppings_avoid: [], pizza_style: [], sort: ASPECTS[o.sort] ? o.sort : '종합',
    exclude_event: o.exclude_event === true || o.exclude_event === 'true', delivery_only: o.delivery_only === true || o.delivery_only === 'true' };
  const addStyle = s => { const x = STYLE_ALIAS[s] || s; if (STYLES.includes(x) && !c.pizza_style.includes(x)) c.pizza_style.push(x); };
  for (const [side, src] of [['toppings_want', o.toppings_want], ['toppings_avoid', o.toppings_avoid]]) {
    for (const x of arr(src)) {
      const k = TOPPING_KO[x] ? x : KO2KEY[x];
      if (k && !c[side].includes(k)) c[side].push(k);
      else if (side === 'toppings_want') addStyle(x);
    }
  }
  arr(o.pizza_style).forEach(addStyle);
  if (c.category && !CATEGORIES.includes(c.category)) {          // '족발'→'족발·보쌈', 그 밖은 메뉴 낱말로
    const hit = CATEGORIES.find(x => x.split('·').includes(c.category) || x.replace('·', '') === c.category);
    if (hit) c.category = hit; else { if (!c.keyword && /^[가-힣 ]{2,8}$/.test(c.category)) c.keyword = c.category; c.category = null; }
  }
  if (c.keyword) {
    const k2 = c.keyword.replace('피자', '').trim();
    if (STYLES.includes(STYLE_ALIAS[k2] || k2)) { addStyle(k2); c.keyword = null; }
    else if (KO2KEY[k2]) { c.toppings_want.push(KO2KEY[k2]); c.keyword = null; }
    else if (/^(피자|pizza)$/i.test(c.keyword)) { c.keyword = null; c.category = c.category || '피자'; }
  }
  c.toppings_want = c.toppings_want.filter(t => !c.toppings_avoid.includes(t));   // 원함·뺌에 같이 있으면 뺌으로(싫다는 말이 더 확실)
  if (c.toppings_want.length || c.toppings_avoid.length || c.pizza_style.length) c.category = c.category || '피자';
  if (!c.intent) c.intent = (c.category || c.region || c.keyword) ? 'search' : 'other';
  return c;
}

// 질문 하나를 조건으로: AI 파서 → 규칙으로 보정 → 이어 묻기 합치기
export async function parseQuestion(env, question, prev, model) {
  const rp = ruleParse(question);
  let c = null, how = 'rules', err = null;
  if (ruleConfident(question, rp)) how = 'rules-sure';     // 규칙으로 확실하면 AI 해석을 건너뛰어 하루 사용량을 아낀다
  else if (env.AI && env.USE_AI !== '0') {
    const ctx = prev ? `이전 대화 조건: ${JSON.stringify(prev)}\n(지역은 새 말에 없으면 이어 쓴다. 토핑·피자 종류는 새 말에 나오면 그것으로 바꾼다)\n` : '';
    try {
      const r = await env.AI.run(model, { messages: [{ role: 'system', content: PARSE_SYSTEM }, { role: 'user', content: ctx + '사용자: ' + question }],
        max_tokens: 300, ...(/gemma|qwen/.test(model) ? { chat_template_kwargs: { enable_thinking: false } } : {}) });
      const t = r && (r.response ?? r.choices?.[0]?.message?.content ?? '');
      c = normalizeCond(typeof t === 'string' ? extractJson(t) : t);
      if (c) how = 'ai'; else err = '파서 JSON 없음';
    } catch (e) { err = '파서 오류: ' + String(e && e.message || e).slice(0, 100); }
  }
  if (!c) return { cond: prev ? mergeHistory(rp, question, prev) : rp, how, err };
  // 규칙이 더 확실한 부분은 규칙 값으로 보정
  if (rp.sort !== '종합') c.sort = rp.sort;
  if (!c.region && rp.region) c.region = rp.region;
  if (c.region && !rp.region && !/천안|아산/.test(c.region) && !resolveRegion(c.region).sigungu && !resolveRegion(c.region).dong && !question.includes(c.region)) c.region = null;   // 질문에 없는 지역을 지어내면 버림
  c.exclude_event = c.exclude_event || rp.exclude_event;
  c.delivery_only = rp.not_delivery ? false : (c.delivery_only || rp.delivery_only);
  if (rp.toppings_avoid.length) c.toppings_want = c.toppings_want.filter(t => !rp.toppings_avoid.includes(t));   // 규칙이 '뺌'으로 본 토핑은 원함에서 제외
  if (rp.intent === 'store') { c.intent = 'store'; c.store_name = rp.store_name; }
  if (!c.toppings_want.length && rp.toppings_want.length) c.toppings_want = rp.toppings_want;
  if (rp.toppings_avoid.length) c.toppings_avoid = [...new Set([...c.toppings_avoid, ...rp.toppings_avoid])].filter(t => !c.toppings_want.includes(t));
  if (c.intent === 'other' && rp.intent === 'search') c.intent = 'search';
  if (prev && c.intent === 'search') {
    const hasTop = rp.toppings_want.length || rp.pizza_style.length || c.toppings_want.length || c.pizza_style.length;
    if (!hasTop && rp.toppings_avoid.length) { c.toppings_want = (prev.toppings_want || []).filter(t => !rp.toppings_avoid.includes(t)); c.pizza_style = prev.pizza_style || []; }
    if (!c.region && prev.region) c.region = prev.region;
  }
  return { cond: c, how, err };
}
