"""가게 검색 도구. LLM이 뽑은 조건(dict)을 받아 DB에서 가게를 찾는다. 결과에 있는 숫자·이름만 답변에 쓸 수 있다."""
from __future__ import annotations

import re
import sqlite3
from functools import lru_cache
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
try:
    import json as _json
    _CFG = _json.loads((_ROOT / 'config.json').read_text(encoding='utf-8-sig'))
except Exception:
    _CFG = {}
# config.json 의 "db" 로 범위를 고른다: data/cheonan.sqlite3 = 천안·아산(배민·쿠팡이츠·요기요·네이버), data/chatbot.sqlite3 = 전국(배민·쿠팡이츠)
DB = _ROOT / _CFG.get('db', 'data/chatbot.sqlite3')
SCOPE = _CFG.get('scope')                     # 예: '천안·아산'. 있으면 범위 밖 지역 질문에 '범위 밖'이라고 답한다
SCOPE_WORDS = _CFG.get('scope_words', ['천안', '아산'])

CATEGORIES = ['피자', '치킨', '마라탕', '족발·보쌈', '찜·탕', '중식', '일식', '분식', '카페·디저트', '햄버거', '고기·구이', '회·해산물',
              '샐러드·건강식', '양식', '아시안', '한식', '야식·주점']
ASPECTS = {'종합': 'score', '맛': '맛', '서비스': '서비스', '가격': '가격', '분위기': '분위기', '재방문': '재방문', '추천': '추천', '리뷰수': 'n_reviews'}
TOPPING_KO = {'pepperoni': '페퍼로니', 'olive': '올리브', 'mushroom': '버섯', 'pepper': '피망', 'onion': '양파', 'ham': '햄', 'corn': '옥수수'}
STYLES = ['포테이토', '고구마', '불고기', '하와이안', '콤비네이션', '마르게리타', '쉬림프', '베이컨', '고르곤졸라', '시카고', '치즈', '바베큐',
          '핫치킨', '트러플', '얇은 도우', '두꺼운 도우']
SIDO_ALIAS = {'서울': '서울', '부산': '부산', '대구': '대구', '인천': '인천', '광주': '광주', '대전': '대전', '울산': '울산', '세종': '세종',
              '경기': '경기', '강원': '강원', '충북': '충북', '충남': '충남', '전북': '전북', '전남': '전남', '경북': '경북', '경남': '경남', '제주': '제주',
              '충청북도': '충북', '충청남도': '충남', '전라북도': '전북', '전라남도': '전남', '경상북도': '경북', '경상남도': '경남', '경기도': '경기', '강원도': '강원'}
MIN_TEXT = int(_CFG.get('min_text', 30))   # 점수 순위에 넣는 최소 본문 리뷰 수(적으면 점수가 극단적)


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


@lru_cache(maxsize=1)
def _places():
    con = connect()
    sgg = sorted({r[0] for r in con.execute('SELECT DISTINCT sigungu FROM store WHERE sigungu IS NOT NULL')}, key=len, reverse=True)
    dong = sorted({r[0] for r in con.execute('SELECT DISTINCT dong FROM store WHERE dong IS NOT NULL')}, key=len, reverse=True)
    names = {r[0] for r in con.execute('SELECT name FROM store') if r[0] and len(r[0]) >= 3}
    con.close()
    return sgg, dong, names


def all_names() -> set[str]:
    return _places()[2]


def resolve_region(text: str | None) -> dict:
    """'강남', '서울 강남구 역삼동', '분당' → {'sido','sigungu','dong'}. 모르는 말은 버린다."""
    out = {'sido': None, 'sigungu': None, 'dong': None}
    if not text:
        return out
    sgg, dong, _ = _places()
    text = str(text).strip()
    for g in sgg:                      # '성남시 분당구' 처럼 두 낱말 시군구가 통째로 있으면 먼저
        if ' ' in g and g in text:
            out['sigungu'] = g; text = text.replace(g, ' ')
            break
    toks = re.split(r'[\s,]+', text)
    for t in toks:
        t2 = re.sub(r'(특별시|광역시|특별자치시|특별자치도)$', '', t)
        if t2 not in SIDO_ALIAS:
            t2 = re.sub(r'(도|시)$', '', t2)
        if t2 in SIDO_ALIAS and not out['sido']:
            out['sido'] = SIDO_ALIAS[t2]; continue
        if not out['sigungu']:
            hit = next((g for g in sgg if g == t or g.split()[-1] == t or re.sub(r'[시군구]$', '', g.split()[-1]) == t), None)
            if not hit:   # '수원', '성남시' 처럼 구가 있는 시 → 시 전체
                hit = next((g.split()[0] for g in sgg if len(g.split()) == 2 and t in (g.split()[0], re.sub(r'시$', '', g.split()[0]))), None)
            if hit:
                out['sigungu'] = hit; continue
        if not out['dong'] and len(t) >= 2:
            hit = next((d for d in dong if d == t or re.sub(r'\d*[동읍면가]$', '', d) == re.sub(r'\d*[동읍면가]$', '', t) and len(re.sub(r'\d*[동읍면가]$', '', t)) >= 2), None)
            if hit:
                out['dong'] = hit
    return out


def region_label(r: dict) -> str:
    return ' '.join(x for x in (r['sido'], r['sigungu'], r['dong']) if x)


@lru_cache(maxsize=1)
def _cols() -> set:
    con = connect(); c = {r[1] for r in con.execute('PRAGMA table_info(store)')}; con.close(); return c


def _has_col(c: str) -> bool:
    return c in _cols()


def out_of_scope(text: str | None) -> bool:
    """범위(예: 천안·아산)가 정해져 있을 때, 지역 말이 있는데 범위 안 지명으로 풀리지 않으면 범위 밖."""
    if not SCOPE or not text or not str(text).strip():
        return False
    t = str(text)
    if any(w in t for w in SCOPE_WORDS):
        return False
    r = resolve_region(t)
    return not (r['sigungu'] or r['dong']) or (r['sido'] not in (None, '충남'))


def _card(k: int, r: dict) -> dict:
    g = lambda c: r.get(c) if r.get(c) == r.get(c) else None          # NaN → None
    return {'rank': k, 'store_key': r['store_key'], 'name': r['name'], 'address': r['address'], 'category': r['category'],
            'lat': r['lat'], 'lng': r['lng'],
            'score': round(r['score'], 1) if r['score'] is not None else None,
            'aspects': {a: (round(r[a]) if r[a] is not None else None) for a in ('맛', '서비스', '가격', '분위기', '재방문', '추천')},
            'n_reviews': int(r['n_reviews']), 'avg_rating5': r['avg_rating5'],
            'event_pct': round(100 * (r['event_share'] or 0), 1),
            'mentions': r.get('mentions'), 'photo': r.get('photo'),
            'platforms': g('platforms'), 'kakao_url': g('kakao_url'), 'naver_url': g('naver_url'), 'phone': g('phone'),
            'naver_rating': g('naver_rating'), 'naver_keywords': g('top_keywords'), 'pizza_menus': g('pizza_menus'),
            'delivery_only': int(r.get('delivery_only') or 0)}


def _score_expr():
    # 본문 리뷰 평균 총점이 있으면 그것을, 없으면 전체 평균
    return 'COALESCE(total_text, total_score)'


def search_stores(cond: dict, limit: int = 5) -> dict:
    """cond: region, category, keyword, toppings_want, toppings_avoid, pizza_style, sort, exclude_event, min_reviews."""
    if out_of_scope(cond.get('region')):
        return {'region': cond.get('region'), 'out_of_scope': SCOPE, 'n_match': 0, 'results': [], 'sort': cond.get('sort') or '종합'}
    con = connect()
    region = resolve_region(cond.get('region'))
    where, args = ['geo_ok = 1'], []
    if region['sido']:
        where.append('sido = ?'); args.append(region['sido'])
    if region['sigungu']:
        where.append("(sigungu = ? OR sigungu LIKE ? || ' %')"); args += [region['sigungu'], region['sigungu']]
    if region['dong']:
        where.append('dong = ?'); args.append(region['dong'])
    cat = cond.get('category') if cond.get('category') in CATEGORIES else None
    kw = (cond.get('keyword') or '').strip() or None
    want = [t for t in (cond.get('toppings_want') or []) if t in TOPPING_KO]
    avoid = [t for t in (cond.get('toppings_avoid') or []) if t in TOPPING_KO and t not in want]
    styles = [s for s in (cond.get('pizza_style') or []) if s in STYLES]
    pizza = bool(want or avoid or styles) or cat == '피자'
    if pizza:
        where.append('is_pizza = 1'); cat = '피자'
    elif cat:
        where.append('category = ?'); args.append(cat)
    if kw and not (pizza and kw in ('피자', 'pizza')) and kw != cat:
        where.append('name LIKE ?'); args.append(f'%{kw}%')
    if cond.get('exclude_event'):
        where.append('COALESCE(event_share, 0) < 0.1')
    if _has_col('delivery_only'):          # 네이버 지도에 없는 가게 = 배달전문점. 기본은 빼고, '배달전문점 보기'면 그것만
        where.append('delivery_only = ?'); args.append(1 if cond.get('delivery_only') else 0)
    min_rev = cond.get('min_reviews')
    min_text = MIN_TEXT if not isinstance(min_rev, (int, float)) else 0
    if isinstance(min_rev, (int, float)):
        where.append('n_reviews >= ?'); args.append(int(min_rev))
    where.append('n_text >= ?'); args.append(min_text)
    sort = cond.get('sort') if cond.get('sort') in ASPECTS else '종합'
    sc = _score_expr()
    rows = [dict(r) for r in con.execute(f'SELECT *, {sc} AS score FROM store WHERE ' + ' AND '.join(where), args)]
    n_match = len(rows)

    # 피자 토핑·종류: 리뷰로 보정된 사진 근거로 점수(원하는 것 많이, 피하는 것 적게)
    items = want + avoid + styles
    if pizza and items and rows:
        photo = {}
        if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'photo_topping'").fetchone():
            cols = {r[1] for r in con.execute('PRAGMA table_info(photo_topping)')}
            add = ', t.n_added, t.n_removed' if 'n_added' in cols else ', 0 AS n_added, 0 AS n_removed'
            for p in con.execute(f"SELECT t.store_key, t.item, t.n_present, s.n_pizza{add} FROM photo_shop s LEFT JOIN photo_topping t ON t.shop_name = s.shop_name "
                                 f"WHERE s.store_key IS NOT NULL AND s.n_pizza >= 3"):
                photo.setdefault(p['store_key'], {'n': p['n_pizza'], 'items': {}})
                if p['item']:
                    photo[p['store_key']]['items'][p['item']] = (p['n_present'], p['n_added'] or 0, p['n_removed'] or 0)
        # 2026-11-25 사용자 요청: 리뷰 언급 비율은 화면·답변에 내보내지 않고, 사진 판정을 보정(리뷰 보강·정정)하는 데만 쓴다.
        # 그래서 순위·표시는 '리뷰로 보정된 사진 근거'만 쓰고, 사진 근거가 없는 가게는 토핑 조건으로는 고르지 않는다.
        rows = [r for r in rows if r['store_key'] in photo]
        for r in rows:
            ph = photo.get(r['store_key'])
            if ph:     # 사진 모델 근거: 피자 사진 n장 중 그 토핑이 보인 장수
                def _ph(i):
                    n, a, d = ph['items'].get(i, (0, 0, 0))
                    note = ', '.join(x for x in (f'리뷰로 보강 {a}' if a else '', f'리뷰로 정정 {d}' if d else '') if x)
                    return f"{n}/{ph['n']}장" + (f'({note})' if note else '')
                r['photo'] = {TOPPING_KO.get(i, i): _ph(i) for i in items}
        # 원하는 토핑이 보인 사진 비율 평균 - 뺄 토핑이 보인 사진 비율 평균(사진 판정은 리뷰 글·주문 메뉴로 보정된 값)
        def fit(r):
            ph = photo[r['store_key']]
            pv = lambda i: ph['items'].get(i, (0, 0, 0))[0] / (ph['n'] + 3)      # 사진이 적은 가게가 우연히 1위가 되지 않게(+3장 보정)
            g = [pv(i) for i in want + styles]
            b = [pv(i) for i in avoid]
            return (sum(g) / len(g) if g else 0) - (sum(b) / len(b) if b else 0)
        for r in rows:
            r['fit'] = fit(r)
        if want or styles:
            rows = [r for r in rows if r['fit'] > 0]
        key = (lambda r: (-(r['fit'] * 100 + (r['score'] or 0) / 20), -r['n_reviews'])) if (want or styles) else \
              (lambda r: (-(r['fit'] * 100 * 3 + (r['score'] or 0) / 5), -r['n_reviews']))   # 빼는 것만: fit=-(뺄 토핑 비율), 적을수록 위
        rows.sort(key=key)
    else:
        col = ASPECTS[sort]
        rows.sort(key=lambda r: (-(r[col] if r[col] is not None else -1), -r['n_reviews']))
    con.close()
    res = [_card(k, r) for k, r in enumerate(rows[:limit], 1)]
    return {'region': region_label(region) or None, 'category': cat, 'keyword': kw, 'sort': sort,
            'toppings_want': [TOPPING_KO[t] for t in want], 'toppings_avoid': [TOPPING_KO[t] for t in avoid], 'pizza_style': styles,
            'exclude_event': bool(cond.get('exclude_event')), 'delivery_only': bool(cond.get('delivery_only')), 'n_match': n_match, 'results': res}


def store_info(name: str, region: str | None = None) -> dict:
    """가게 이름(일부)으로 찾기. 리뷰 많은 순 최대 3곳."""
    con = connect()
    name = (name or '').strip()
    if not name:
        return {'results': []}
    reg = resolve_region(region)
    where, args = ["REPLACE(REPLACE(name, ' ', ''), '-', '') LIKE ?"], [f"%{re.sub(r'[ -]', '', name)}%"]     # 띄어쓰기·하이픈 무시
    if reg['sido']:
        where.append('sido = ?'); args.append(reg['sido'])
    if reg['sigungu']:
        where.append("(sigungu = ? OR sigungu LIKE ? || ' %')"); args += [reg['sigungu'], reg['sigungu']]
    rows = [dict(r) for r in con.execute(f'SELECT *, {_score_expr()} AS score FROM store WHERE ' + ' AND '.join(where) + ' ORDER BY n_reviews DESC LIMIT 3', args)]
    con.close()
    res = [_card(k, r) for k, r in enumerate(rows, 1)]
    return {'query_name': name, 'results': res}
