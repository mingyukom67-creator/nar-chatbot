// 나르챗봇 API (Cloudflare Pages Functions). /api/* 전부를 여기서 처리한다.
// 바인딩: DB(D1: 회원·찜·질문 기록), AI(Workers AI, 선택), 비밀 값: SESSION_SECRET. 환경 변수: AI_MODEL, USE_AI('0' 이면 정형 답변만)
import * as K from '../_lib/core.js';
import { parseQuestion } from '../_lib/parser.js';
import { hashPassword, checkPassword, makeSession, readSession, cookie } from '../_lib/auth.js';

const json = (o, status = 200, headers = {}) => new Response(JSON.stringify(o), { status, headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', ...headers } });
// ---- 리뷰 자동 검열: 걸리면 숨긴 채로 저장하고 관리자 화면 '리뷰 검열'에서 승인/숨김 ----
const BAD_WORDS = ['씨발', '시발', '씨바', '씨팔', 'ㅅㅂ', 'ㅆㅂ', '병신', 'ㅂㅅ', '븅신', '개새', '새끼', '좆', 'ㅈ같', '지랄', 'ㅈㄹ', '미친놈', '미친년', '닥쳐', '꺼져', '엿먹', '니애미', '느금', '애미', '애비', '창녀', '등신'];
function screenReview(text) {
  const t = String(text).replace(/\s+/g, '').replace(/출시발|시발점|시발역/g, '');   // '출시 발표', '시발점' 같은 정상 낱말은 빼고 검사
  const bad = BAD_WORDS.find(w => t.includes(w));
  if (bad) return '욕설·비속어';
  if (/https?:\/\/|www\.|\.com\b|\.kr\b|open\.kakao/i.test(text)) return '링크';
  if (/01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}|0\d{1,2}[-\s.]\d{3,4}[-\s.]\d{4}|카톡\s*아이디|카카오톡\s*id/i.test(text)) return '연락처';
  if (/(.)\1{9,}/.test(t)) return '도배';
  return null;
}
const REPORT_HIDE = 3;                                            // 서로 다른 회원 신고가 이만큼 쌓이면 자동 숨김
const now = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 19);       // 한국 시각
const USERNAME_RE = /^[A-Za-z0-9가-힣_.-]{3,20}$/;

async function currentUser(env, request) {
  const uid = await readSession(env, request);
  if (!uid || !env.DB) return null;
  return await env.DB.prepare('SELECT id, username, role FROM users WHERE id = ?').bind(uid).first();
}

async function llmAnswer(env, question, tool) {
  if (!env.AI || env.USE_AI === '0') return null;
  const model = env.AI_MODEL || '@cf/google/gemma-4-26b-a4b-it';
  try {
    const r = await env.AI.run(model, { messages: [{ role: 'system', content: K.ANSWER_SYSTEM }, { role: 'user', content: `[질문]\n${question}\n\n[검색 결과]\n${K.toolText(tool)}` }], max_tokens: 1200, reasoning_effort: 'low', chat_template_kwargs: { enable_thinking: false } });
    let t = r && (r.response ?? r.result?.response ?? r.choices?.[0]?.message?.content ?? r.output_text ?? '');
    if (typeof t !== 'string') t = JSON.stringify(t);
    t = t.replace(/<think>[\s\S]*?<\/think>/g, '').trim();
    if (!t) return { err: 'AI 빈 응답: ' + JSON.stringify(r.choices ? r.choices[0] : r).slice(0, 400) };
    return t ? { text: t } : { err: 'AI 빈 응답' };
  } catch (e) { return { err: 'AI 오류: ' + String(e && e.message || e).slice(0, 120) }; }
}

async function answer(env, question, cond, t0) {
  const tool = cond.intent === 'store' && cond.store_name ? K.storeInfo(cond.store_name) : K.searchStores(cond);
  let ans = null, path = 'rules', problems = [];
  if ((tool.results || []).length) {
    const a = await llmAnswer(env, question, tool);
    if (a && a.text) { problems = K.guard(a.text, tool); if (!problems.length) { ans = a.text; path = 'ai'; } }
    else if (a && a.err) problems = [a.err];
  }
  if (!ans) { ans = K.templateAnswer(tool); path += '+template'; }
  return { answer: ans, path, cond, tool, problems, seconds: Math.round((Date.now() - t0) / 10) / 100 };
}

async function logQuery(env, uid, kind, question, r) {
  if (!env.DB) return;
  try {
    await env.DB.prepare('INSERT INTO query_log (ts, user_id, kind, question, cond, path, seconds, n_results, problems) VALUES (?,?,?,?,?,?,?,?,?)')
      .bind(now(), uid, kind, String(question).slice(0, 500), JSON.stringify(r.cond), r.path, r.seconds, (r.tool?.results || []).length, JSON.stringify(r.problems || [])).run();
  } catch (e) { /* 기록 실패가 답변을 막지 않게 */ }
}
const out = r => ({ answer: r.answer, path: r.path, cond: r.cond, cards: r.tool?.results || [], seconds: r.seconds, n_match: r.tool?.n_match ?? null });

export async function onRequest(ctx) {
  const { request, env, params } = ctx;
  const p = '/' + (params.path || []).join('/');
  const m = request.method;
  const body = m === 'POST' ? await request.json().catch(() => ({})) : {};
  const t0 = Date.now();
  const user = await currentUser(env, request);
  const requireLogin = env.REQUIRE_LOGIN === '1';

  if (p === '/status') return json({ features: ['feedback'], model: env.AI && env.USE_AI !== '0' ? (env.AI_MODEL || '@cf/google/gemma-4-26b-a4b-it') : null, llm: !!env.AI && env.USE_AI !== '0', stores: K.META.stores });

  // ---- 파서 시험(내 PC 의 wrangler pages dev 에서 .dev.vars 의 DEBUG_PARSE=1 일 때만. 실제 사이트에서는 꺼져 있음) ----
  if (p === '/parse-test' && m === 'POST' && env.DEBUG_PARSE === '1') {
    const t1 = Date.now();
    const e2 = body.model === 'rules' ? { ...env, USE_AI: '0' } : env;
    const P = await parseQuestion(e2, String(body.message || ''), body.prev || null, body.model && body.model !== 'rules' ? body.model : (env.AI_MODEL || '@cf/google/gemma-4-26b-a4b-it'));
    return json({ ...P, region_resolved: K.resolveRegion(P.cond.region), out_of_scope: K.outOfScope(P.cond.region), ms: Date.now() - t1 });
  }

  // ---- 챗봇 ----
  if (p === '/chat' && m === 'POST') {
    if (requireLogin && !user) return json({ error: '로그인한 뒤에 쓸 수 있어요.', need_login: true }, 401);
    const q = String(body.message || '').trim().slice(0, 500);
    if (!q) return json({ error: '빈 메시지' }, 400);
    const hist = Array.isArray(body.history) ? body.history.slice(-3) : [];
    const P = await parseQuestion(env, q, hist.length ? hist[hist.length - 1].cond : null, env.AI_MODEL || '@cf/google/gemma-4-26b-a4b-it');   // AI 파서 → 규칙 보정
    const c = P.cond;
    if (body.delivery_only) c.delivery_only = true;
    const tag = r => { r.path = (P.how === 'ai' ? 'ai파서+' : P.how === 'rules-sure' ? '규칙확실+' : '규칙파서+') + r.path; if (P.err) r.problems = [...(r.problems || []), P.err]; return r; };
    if (c.intent === 'other') {
      const r = { answer: '안녕하세요, 천안·아산 맛집 추천 도우미 나르챗봇이에요. 동네(예: 불당동, 두정동, 배방)와 먹고 싶은 메뉴를 알려 주세요. 예: "두정동 가성비 치킨", "불당동 올리브 빼고 페퍼로니 많은 피자"',
        path: 'rules', cond: c, tool: null, seconds: Math.round((Date.now() - t0) / 10) / 100 };
      tag(r);
      ctx.waitUntil(logQuery(env, user?.id ?? null, 'chat', q, r));
      return json(out(r));
    }
    const r = tag(await answer(env, q, c, t0));
    ctx.waitUntil(logQuery(env, user?.id ?? null, 'chat', q, r));
    return json(out(r));
  }
  if (p === '/search' && m === 'POST') {
    if (requireLogin && !user) return json({ error: '로그인한 뒤에 쓸 수 있어요.', need_login: true }, 401);
    const c = { intent: 'search' };
    for (const k of K.KEYS) if (k !== 'intent') c[k] = body[k] ?? (/^(toppings|pizza)/.test(k) ? [] : null);
    c.sort = c.sort || '종합';
    const q = K.describeCond(c);
    const r = await answer(env, q, c, t0);
    ctx.waitUntil(logQuery(env, user?.id ?? null, 'form', q, r));
    return json({ ...out(r), question: q });
  }

  // ---- 회원 ----
  if (p === '/auth/me') return json({ user, require_login: requireLogin });
  if (p.startsWith('/auth/') && m === 'POST' && !env.SESSION_SECRET)     // 로그인 서명 키가 없으면 500 대신 알아볼 수 있는 안내
    return json({ error: '서버에 로그인 키(SESSION_SECRET)가 설정되지 않았어요. cloudflare/.dev.vars.example 을 참고해 주세요.' }, 503);
  if (p === '/auth/register' && m === 'POST') {
    const u = String(body.username || '').trim(), pw = String(body.password || '');
    if (!USERNAME_RE.test(u)) return json({ error: '아이디는 3~20자의 한글·영문·숫자(_ . - 포함)로 정해 주세요.' }, 400);
    if (pw.length < 8) return json({ error: '비밀번호는 8자 이상으로 정해 주세요.' }, 400);
    if (await env.DB.prepare('SELECT 1 FROM users WHERE username = ?').bind(u).first()) return json({ error: '이미 쓰고 있는 아이디예요.' }, 400);
    const first = (await env.DB.prepare('SELECT COUNT(*) AS n FROM users').first()).n === 0;
    const role = first ? 'dev' : 'user';
    const res = await env.DB.prepare('INSERT INTO users (username, pw_hash, role, created_at) VALUES (?, ?, ?, ?)').bind(u, await hashPassword(pw), role, now()).run();
    const id = res.meta.last_row_id;
    return json({ user: { id, username: u, role }, first_dev: first }, 200, { 'Set-Cookie': cookie(await makeSession(env, id), 14 * 86400) });
  }
  if (p === '/auth/login' && m === 'POST') {
    const r = await env.DB.prepare('SELECT * FROM users WHERE username = ?').bind(String(body.username || '').trim()).first();
    if (!r || !(await checkPassword(String(body.password || ''), r.pw_hash))) {
      await new Promise(x => setTimeout(x, 800));
      return json({ error: '아이디 또는 비밀번호가 맞지 않아요.' }, 401);
    }
    await env.DB.prepare('UPDATE users SET last_login = ? WHERE id = ?').bind(now(), r.id).run();
    return json({ user: { id: r.id, username: r.username, role: r.role } }, 200, { 'Set-Cookie': cookie(await makeSession(env, r.id), 14 * 86400) });
  }
  if (p === '/auth/logout' && m === 'POST') return json({ ok: true }, 200, { 'Set-Cookie': cookie('', 0) });

  // ---- 찜 ----
  if (p.startsWith('/bookmarks')) {
    if (!user) return json({ error: '찜하려면 로그인해 주세요.' }, 401);
    if (m === 'POST') {
      await env.DB.prepare('INSERT OR REPLACE INTO bookmarks (user_id, store_key, name, address, lat, lng, score, created_at) VALUES (?,?,?,?,?,?,?,?)')
        .bind(user.id, String(body.store_key).slice(0, 200), String(body.name || '').slice(0, 100), String(body.address || '').slice(0, 200), body.lat ?? null, body.lng ?? null, body.score ?? null, now()).run();
    } else if (m === 'DELETE') {
      await env.DB.prepare('DELETE FROM bookmarks WHERE user_id = ? AND store_key = ?').bind(user.id, decodeURIComponent(p.slice('/bookmarks/'.length))).run();
    }
    const { results } = await env.DB.prepare('SELECT * FROM bookmarks WHERE user_id = ? ORDER BY created_at DESC').bind(user.id).all();
    return json({ items: results });
  }

  // ---- 의견 보내기 · 오류 제보 (로그인 없이도 가능) ----
  if (p === '/feedback' && m === 'POST') {
    if (body.website) return json({ ok: true });                       // 스팸 봇용 함정 칸(사람은 비워 둠)
    const kind = body.kind === 'bug' ? 'bug' : 'opinion';
    const msg = String(body.message || '').trim();
    if (msg.length < 2) return json({ error: '내용을 적어 주세요.' }, 400);
    if (msg.length > 1000) return json({ error: '1,000자 이내로 적어 주세요.' }, 400);
    const ctxJson = JSON.stringify(body.context || {}).slice(0, 2000);
    await env.DB.prepare('INSERT INTO feedback (ts, kind, user_id, message, store_key, store_name, context) VALUES (?,?,?,?,?,?,?)')
      .bind(now(), kind, user?.id ?? null, msg, body.store_key ? String(body.store_key).slice(0, 200) : null, body.store_name ? String(body.store_name).slice(0, 100) : null, ctxJson).run();
    return json({ ok: true });
  }

  // ---- 이용자 리뷰 ----
  if (p === '/reviews/summary') {
    const keys = String(new URL(request.url).searchParams.get('keys') || '').split(',').filter(Boolean).slice(0, 20);
    if (!keys.length) return json({ items: {} });
    const { results } = await env.DB.prepare(`SELECT store_key, COUNT(*) AS n, ROUND(AVG(rating), 2) AS avg FROM user_reviews WHERE status = 'visible' AND store_key IN (${keys.map(() => '?').join(',')}) GROUP BY store_key`).bind(...keys).all();
    return json({ items: Object.fromEntries(results.map(r => [r.store_key, { n: r.n, avg: r.avg }])) });
  }
  if (p === '/reviews' && m === 'GET') {
    const key = new URL(request.url).searchParams.get('store') || '';
    const { results } = await env.DB.prepare(`SELECT r.id, r.ts, r.rating, r.body, r.menu, r.user_id, u.username FROM user_reviews r JOIN users u ON u.id = r.user_id
      WHERE r.store_key = ? AND r.status = 'visible' ORDER BY r.id DESC LIMIT 30`).bind(key).all();
    return json({ items: results.map(r => ({ ...r, mine: !!user && r.user_id === user.id, user_id: undefined })) });
  }
  if (p === '/reviews' && m === 'POST') {
    return json({ error: '리뷰 쓰기 기능은 지금 쓰지 않아요.' }, 410);   // 2026-12-01 사용자 요청으로 끔(표·검열 코드는 남겨 둠)
    if (!user) return json({ error: '리뷰를 쓰려면 로그인해 주세요.', need_login: true }, 401);
    const key = String(body.store_key || '').slice(0, 200), rating = parseInt(body.rating, 10), text = String(body.body || '').trim();
    if (!key) return json({ error: '가게를 알 수 없어요.' }, 400);
    if (!(rating >= 1 && rating <= 5)) return json({ error: '별점을 1~5 중에서 골라 주세요.' }, 400);
    if (text.length < 5 || text.length > 500) return json({ error: '리뷰는 5~500자로 적어 주세요.' }, 400);
    const today = now().slice(0, 10);
    if (await env.DB.prepare('SELECT 1 FROM user_reviews WHERE user_id = ? AND store_key = ? AND ts >= ?').bind(user.id, key, today).first())
      return json({ error: '같은 가게에는 하루에 리뷰 하나만 쓸 수 있어요.' }, 429);
    const menu = body.menu ? String(body.menu).slice(0, 100) : null;
    const flag = screenReview(text + ' ' + (menu || ''));
    await env.DB.prepare('INSERT INTO user_reviews (ts, store_key, store_name, user_id, rating, body, menu, status, flag) VALUES (?,?,?,?,?,?,?,?,?)')
      .bind(now(), key, String(body.store_name || '').slice(0, 100), user.id, rating, text, menu, flag ? 'hidden' : 'visible', flag).run();
    return json({ ok: true, held: !!flag, reason: flag });
  }
  const rr = p.match(/^\/reviews\/(\d+)\/report$/);
  if (rr && m === 'POST') {
    if (!user) return json({ error: '신고하려면 로그인해 주세요.', need_login: true }, 401);
    const r = await env.DB.prepare('SELECT user_id FROM user_reviews WHERE id = ?').bind(+rr[1]).first();
    if (!r) return json({ error: '리뷰를 찾을 수 없어요.' }, 404);
    if (r.user_id === user.id) return json({ error: '내 리뷰는 신고할 수 없어요.' }, 400);
    const ins = await env.DB.prepare('INSERT OR IGNORE INTO review_reports (review_id, user_id, ts, reason) VALUES (?,?,?,?)')
      .bind(+rr[1], user.id, now(), String(body.reason || '').slice(0, 200) || null).run();
    if (!ins.meta.changes) return json({ error: '이미 신고한 리뷰예요.' }, 409);
    await env.DB.prepare(`UPDATE user_reviews SET reports = reports + 1,
      status = CASE WHEN reports + 1 >= ? AND COALESCE(flag, '') <> 'ok' THEN 'hidden' ELSE status END,
      flag = CASE WHEN reports + 1 >= ? AND COALESCE(flag, '') <> 'ok' THEN '신고 누적' ELSE flag END WHERE id = ?`).bind(REPORT_HIDE, REPORT_HIDE, +rr[1]).run();
    return json({ ok: true });
  }
  const rd = p.match(/^\/reviews\/(\d+)$/);
  if (rd && m === 'DELETE') {
    if (!user) return json({ error: '로그인이 필요해요.' }, 401);
    const r = await env.DB.prepare('SELECT user_id FROM user_reviews WHERE id = ?').bind(+rd[1]).first();
    if (!r || (r.user_id !== user.id && user.role !== 'dev')) return json({ error: '내가 쓴 리뷰만 지울 수 있어요.' }, 403);
    await env.DB.prepare('DELETE FROM user_reviews WHERE id = ?').bind(+rd[1]).run();
    return json({ ok: true });
  }

  // ---- 개발자 ----
  if (p.startsWith('/dev/')) {
    if (!user || user.role !== 'dev') return json({ error: '개발자만 볼 수 있어요.' }, 403);
    const DB = env.DB;
    if (p === '/dev/overview') {
      const one = async (q, ...a) => (await DB.prepare(q).bind(...a).first())?.n ?? 0;
      const today = now().slice(0, 10);
      const paths = {}; for (const r of (await DB.prepare('SELECT path, COUNT(*) AS n FROM query_log GROUP BY path').all()).results) paths[r.path || '-'] = r.n;
      const S = K.META;
      return json({
        stats: { queries: await one('SELECT COUNT(*) AS n FROM query_log'), today: await one('SELECT COUNT(*) AS n FROM query_log WHERE ts >= ?', today),
          avg_seconds: (await DB.prepare('SELECT ROUND(AVG(seconds), 2) AS n FROM query_log').first())?.n, no_result: await one('SELECT COUNT(*) AS n FROM query_log WHERE n_results = 0'),
          guard_fail: await one("SELECT COUNT(*) AS n FROM query_log WHERE problems IS NOT NULL AND problems != '[]'"), paths,
          daily: (await DB.prepare("SELECT substr(ts,1,10) AS day, COUNT(*) AS n, ROUND(AVG(seconds),2) AS sec FROM query_log GROUP BY day ORDER BY day DESC LIMIT 14").all()).results,
          top_questions: (await DB.prepare("SELECT question, COUNT(*) AS n FROM query_log WHERE kind = 'chat' GROUP BY question ORDER BY n DESC LIMIT 10").all()).results,
          users: await one('SELECT COUNT(*) AS n FROM users'), bookmarks: await one('SELECT COUNT(*) AS n FROM bookmarks'),
          feedback_new: await one("SELECT COUNT(*) AS n FROM feedback WHERE status = 'new'"), user_reviews: await one("SELECT COUNT(*) AS n FROM user_reviews WHERE status = 'visible'"),
          bug_new: await one("SELECT COUNT(*) AS n FROM feedback WHERE status = 'new' AND kind = 'bug'"), opinion_new: await one("SELECT COUNT(*) AS n FROM feedback WHERE status = 'new' AND kind = 'opinion'"),
          review_queue: await one("SELECT COUNT(*) AS n FROM user_reviews WHERE status = 'hidden' AND flag IS NOT NULL AND flag NOT IN ('ok', '관리자 숨김')") },
        data: { db: 'Cloudflare D1 + 내장 가게 데이터', scope: '천안·아산', stores: S.stores, pizza: S.pizza, with_photo: S.with_photo, reviews: S.reviews, built_at: S.built_at,
          by_sigungu: S.by_sigungu, by_category: S.by_category },
        model: { name: env.AI_MODEL || '@cf/google/gemma-4-26b-a4b-it', llm: !!env.AI && env.USE_AI !== '0', require_login: requireLogin, map_data: '내장 지도' } });
    }
    if (p === '/dev/queries') return json({ items: (await DB.prepare('SELECT q.*, u.username FROM query_log q LEFT JOIN users u ON u.id = q.user_id ORDER BY q.id DESC LIMIT 100').all()).results });
    if (p === '/dev/users') return json({ items: (await DB.prepare(`SELECT u.id, u.username, u.role, u.created_at, u.last_login,
        (SELECT COUNT(*) FROM bookmarks b WHERE b.user_id = u.id) AS n_bookmarks, (SELECT COUNT(*) FROM query_log q WHERE q.user_id = u.id) AS n_queries FROM users u ORDER BY u.id`).all()).results });
    const rm = p.match(/^\/dev\/users\/(\d+)\/role$/);
    if (rm && m === 'POST') {
      const role = body.role; if (!['user', 'dev'].includes(role)) return json({ error: '알 수 없는 역할' }, 400);
      if (role === 'user' && (await DB.prepare("SELECT COUNT(*) AS n FROM users WHERE role = 'dev' AND id != ?").bind(+rm[1]).first()).n === 0) return json({ error: '개발자가 한 명은 있어야 해요.' }, 400);
      await DB.prepare('UPDATE users SET role = ? WHERE id = ?').bind(role, +rm[1]).run();
      return json({ items: (await DB.prepare('SELECT id, username, role, created_at, last_login, 0 AS n_bookmarks, 0 AS n_queries FROM users ORDER BY id').all()).results });
    }
    if (p === '/dev/feedback') {
      const { results } = await DB.prepare('SELECT f.*, u.username FROM feedback f LEFT JOIN users u ON u.id = f.user_id ORDER BY f.id DESC LIMIT 200').all();
      return json({ items: results });
    }
    const fs = p.match(/^\/dev\/feedback\/(\d+)$/);
    if (fs && m === 'POST') {
      const st = ['new', 'checking', 'done'].includes(body.status) ? body.status : 'new';
      await DB.prepare('UPDATE feedback SET status = ?, memo = ? WHERE id = ?').bind(st, body.memo ? String(body.memo).slice(0, 500) : null, +fs[1]).run();
      return json({ ok: true });
    }
    if (p === '/dev/reviews') {
      const { results } = await DB.prepare(`SELECT r.*, u.username, (SELECT GROUP_CONCAT(COALESCE(rp.reason, '사유 없음'), ' / ') FROM review_reports rp WHERE rp.review_id = r.id) AS report_reasons
        FROM user_reviews r JOIN users u ON u.id = r.user_id ORDER BY (r.flag IS NOT NULL AND r.flag <> 'ok' AND r.status = 'hidden') DESC, r.reports DESC, r.id DESC LIMIT 300`).all();
      return json({ items: results });
    }
    const rs = p.match(/^\/dev\/reviews\/(\d+)$/);
    if (rs && m === 'POST') {
      if (body.action === 'delete') { await DB.prepare('DELETE FROM user_reviews WHERE id = ?').bind(+rs[1]).run(); return json({ ok: true }); }
      const vis = body.status === 'hidden' ? 'hidden' : 'visible';
      // 보이게 하면 '승인(ok)'으로 표시해 이후 신고로 다시 자동 숨김되지 않게, 숨기면 사유를 '관리자 숨김'으로
      await DB.prepare(`UPDATE user_reviews SET status = ?, flag = CASE WHEN ? = 'visible' THEN 'ok' ELSE COALESCE(NULLIF(flag, 'ok'), '관리자 숨김') END WHERE id = ?`).bind(vis, vis, +rs[1]).run();
      return json({ ok: true });
    }
    if (p === '/dev/search-test' && m === 'POST') {
      const c = { intent: 'search', sort: '종합', toppings_want: [], toppings_avoid: [], pizza_style: [], ...body };
      const tool = K.searchStores(c);
      return json({ cond: c, tool_text: K.toolText(tool), results: tool.results, n_match: tool.n_match });
    }
  }
  return json({ error: '없는 주소예요.' }, 404);
}
