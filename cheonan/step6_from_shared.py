"""지도와 같은 가게 목록 쓰기: 카카오맵_연동\공통_매장표_천안아산.csv(지도 작업에서 만든 공통 매장표)를 그대로 가게 표로 쓰고,
챗봇에만 필요한 것(리뷰 토핑 언급, 사진 근거, 네이버 키워드·메뉴·전화·링크, 동 이름, 음식 분류)만 덧붙인다.
가게 수·좌표·점수는 공통 매장표 값을 바꾸지 않는다.
출력: data/cheonan_shared.sqlite3, web/mapdata_shared/stores.js·config.js
적용: config.json 의 db 를 data/cheonan_shared.sqlite3, map_data 를 web/mapdata_shared 로 바꾼다(공통 매장표가 확정된 뒤)."""
import json, math, re, shutil, sqlite3, time
from collections import defaultdict
from pathlib import Path
import numpy as np, pandas as pd, requests

ROOT = Path(__file__).resolve().parent.parent
CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'
N88 = Path(r'C:\Users\mingy\Downloads\천안아산_피자집88곳_종합_20261123')
C = ROOT / 'data' / 'cheonan'
SHARED = CODEX / '카카오맵_연동' / '공통_매장표_천안아산.csv'
OUT = ROOT / 'data' / 'cheonan_shared.sqlite3'
import importlib.util
spec = importlib.util.spec_from_file_location('s4', ROOT / 'cheonan' / 'step4_build_db.py')   # PATS(토핑 정규식)만 쓰려고 소스에서 꺼낸다
src = (ROOT / 'cheonan' / 'step4_build_db.py').read_text(encoding='utf-8')
ns = {}; exec(src[src.index('TOPPINGS = {'):src.index('\n\n\ndef core')], {'re': re}, ns)
PATS = ns['PATS']

S = pd.read_csv(SHARED, encoding='utf-8-sig')
S['kid'] = S.kakao_place_id.map(lambda v: f'kakao:{int(v)}' if v == v else None)
print('공통 매장표:', len(S), '피자', int(S.is_pizza.sum()))

# 키 대응: 기존 키 → 공통 store_id, 카카오 장소 → 공통 store_id
old2s, kak2s = {}, {}
for _, r in S.iterrows():
    for k in str(r.old_store_keys).split(';') if r.old_store_keys == r.old_store_keys else []:
        old2s[k] = r.store_id
    if r.kid:
        kak2s[r.kid] = r.store_id

# 음식 분류: 기존 가게는 기존 DB 분류, 새 가게는 카카오 분류
old_con = sqlite3.connect(ROOT / 'data' / 'chatbot.sqlite3')
oc = dict(old_con.execute('SELECT store_key, category FROM store').fetchall())
old_pm = pd.read_sql('SELECT * FROM pizza_mention', old_con)


def category(r):
    if r.is_pizza == 1:
        return '피자'
    for k in str(r.old_store_keys).split(';'):
        if k in oc:
            return oc[k]
    kc = str(r.kakao_category)
    for cat, pat in [('치킨', '치킨'), ('중식', '중식|중국'), ('일식', '일식|초밥|돈까스'), ('분식', '분식'), ('카페·디저트', '카페|디저트|제과'),
                     ('햄버거', '햄버거'), ('양식', '양식|파스타|이탈리'), ('한식', '한식'), ('고기·구이', '육류|고기')]:
        if re.search(pat, kc):
            return cat
    return '기타'


# 피자 토핑 언급: 기존 집계 + 새 리뷰(본문 + 주문 메뉴)
NR = pd.read_csv(C / 'new_reviews_scored.csv', encoding='utf-8-sig')
SM = pd.read_csv(C / 'store_map.csv', encoding='utf-8-sig', dtype=str)
pmap = {(r['플랫폼'], r['가게명']): 'kakao:' + r['place_id'] for _, r in SM.iterrows()}
NR['kid'] = [pmap.get((a, b)) for a, b in zip(NR['플랫폼'], NR['가게명'])]
NR['menu'] = NR['주문메뉴'].fillna('')
NV = pd.read_csv(C / 'naver_reviews_scored.csv', encoding='utf-8-sig')
NK = pd.read_csv(C / 'naver_kakao.csv', encoding='utf-8-sig', dtype={'kakao_id': str})
NK = NK[NK['판정'].str.startswith('있음')]
NV['kid'] = NV.shop_key.map({r.shop_key: 'kakao:' + r.kakao_id for _, r in NK.iterrows()})
NV['menu'] = NV.ordered_item.fillna('')
R = pd.concat([NR[['kid', 'review_text', 'menu']], NV[['kid', 'review_text', 'menu']]], ignore_index=True)
R['sid'] = R.kid.map(kak2s)
R = R[R.sid.notna()].copy()
R['blob'] = (R.review_text.fillna('') + ' ' + R.menu).str.lower()
R = R[R.blob.str.strip() != '']
cnt, den = defaultdict(int), defaultdict(int)
for sk, g in old_pm.groupby('store_key'):
    sid = old2s.get(sk)
    if sid:
        den[sid] += int(g.n_text.max())
        for _, m in g.iterrows():
            cnt[(sid, m['item'])] += int(m.n_mention)
for sid, g in R.groupby('sid'):
    den[sid] += len(g)
    for item, (kind, p) in PATS.items():
        c = int(g.blob.str.contains(p).sum())
        if c:
            cnt[(sid, item)] += c
PM = pd.DataFrame([{'store_key': k, 'item': it, 'kind': PATS[it][0], 'n_mention': n, 'n_text': den[k], 'share': n / den[k] if den[k] else None}
                   for (k, it), n in cnt.items()])

# 동 이름(좌표 → 법정동, 캐시 공유)
key = json.loads((CODEX / '카카오맵_연동' / 'config.json').read_text(encoding='utf-8-sig'))['kakao_rest_key']
cache = C / 'dong_cache.json'
dc = json.loads(cache.read_text(encoding='utf-8')) if cache.exists() else {}
dongs = []
for _, r in S.iterrows():
    k = f'{r.lat:.6f},{r.lng:.6f}'
    if k not in dc:
        x = requests.get('https://dapi.kakao.com/v2/local/geo/coord2regioncode.json', params={'x': r.lng, 'y': r.lat},
                         headers={'Authorization': f'KakaoAK {key}'}, timeout=10); time.sleep(0.2)
        docs = x.json().get('documents', []) if x.status_code == 200 else []
        b = next((d for d in docs if d.get('region_type') == 'B'), None)
        dc[k] = b['region_3depth_name'] if b else None
    dongs.append(dc[k])
cache.write_text(json.dumps(dc, ensure_ascii=False), encoding='utf-8')

# 네이버 부가 정보
x88 = pd.read_csv(N88 / '가게목록_한눈에.csv', encoding='utf-8-sig').set_index('shop_key')
summ = pd.read_csv(N88 / '01_가게정보' / 'shop_summary.csv', encoding='utf-8-sig').set_index('place_id')
kwd = pd.read_csv(N88 / '03_리뷰' / 'review_keywords.csv', encoding='utf-8-sig')
kwd = kwd[kwd.kind == 'voted'].sort_values('count', ascending=False)
nav = {}
for _, n in NK.iterrows():
    sid = kak2s.get('kakao:' + n.kakao_id)
    if sid and n.shop_key in x88.index:
        a = x88.loc[n.shop_key]
        pm = summ.loc[int(a['place_id'])]['피자메뉴'] if int(a['place_id']) in summ.index else None
        nav[sid] = {'naver_url': a['네이버링크'], 'phone': a['전화'] if a['전화'] == a['전화'] else None,
                    'top_keywords': ', '.join(f'{l}({int(c)})' for l, c in kwd[kwd.shop_key == n.shop_key][['label', 'count']].head(4).values),
                    'pizza_menus': str(pm)[:300] if isinstance(pm, str) else None}

ST = pd.DataFrame({
    'store_key': S.store_id, 'name': S['name'], 'address': S.address, 'sido': '충남', 'sigungu': S.sigungu, 'dong': dongs,
    'lat': S.lat, 'lng': S.lng, 'geo_ok': 1, 'platforms': S.platforms.fillna('').str.replace('배달의민족', '배민'),
    'n_reviews': S.n_reviews, 'n_text': S.n_text, 'avg_rating5': S.avg_rating5, 'event_share': S.event_share, 'p_event': S.mean_p_event,
    'total_score': S.score_all, 'total_text': S.score_text,
    '맛': S['맛'], '서비스': S['서비스'], '가격': S['가격'], '분위기': S['분위기·시설'], '재방문': S['재방문'], '추천': S['추천'],
    'category': S.apply(category, axis=1), 'is_pizza': S.is_pizza, 'kakao_url': S.kakao_url,
    'n_new_reviews': S.recent_n, 'old_store_keys': S.old_store_keys})
for c in ('naver_url', 'phone', 'top_keywords', 'pizza_menus'):
    ST[c] = ST.store_key.map(lambda k: nav.get(k, {}).get(c))
ST['pizza_text'] = ST.store_key.map(den).fillna(0).astype(int)

if OUT.exists():
    OUT.unlink()
con = sqlite3.connect(OUT)
ST.to_sql('store', con, index=False)
PM.to_sql('pizza_mention', con, index=False)
ps = pd.read_csv(C / 'photo_shop.csv', encoding='utf-8-sig'); pt = pd.read_csv(C / 'photo_topping.csv', encoding='utf-8-sig')
ps['store_key'] = ps.store_key.map(kak2s); pt['store_key'] = pt.store_key.map(kak2s)
ps, pt = ps[ps.store_key.notna()], pt[pt.store_key.notna()]
ps.assign(shop_name=ps.store_key)[['shop_name', 'store_key', 'n_photos', 'n_pizza']].to_sql('photo_shop', con, index=False)
extra = [c for c in ('n_vision', 'n_added', 'n_removed') if c in pt.columns]       # step7(리뷰로 보강) 결과가 있으면 함께
pt.assign(shop_name=pt.store_key, mean_share=None)[['shop_name', 'store_key', 'item', 'n_present', 'n_pizza', 'mean_share'] + extra].to_sql('photo_topping', con, index=False)
con.executescript("""CREATE UNIQUE INDEX store_pk ON store(store_key); CREATE INDEX store_region ON store(sido, sigungu);
CREATE INDEX store_cat ON store(category); CREATE INDEX pm_item ON pizza_mention(item, store_key);
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT); INSERT INTO meta VALUES ('scope', '천안·아산'), ('source', '공통_매장표_천안아산.csv'), ('built_at', datetime('now'));""")
con.commit(); con.close()
print('챗봇 DB', len(ST), '피자', int(ST.is_pizza.sum()), '토핑 언급 가게', PM.store_key.nunique(), '사진 근거', len(ps), '네이버 정보', len(nav))

# 지도 데이터(같은 행)
M = ROOT / 'web' / 'mapdata_shared'; M.mkdir(parents=True, exist_ok=True)
cols = ['name', 'lat', 'lng', 'platforms', 'n_reviews', 'avg_rating5', 'event_label_share', 'mean_p_event', 'address', 'total_score',
        '맛', '서비스', '가격', '분위기·시설', '재방문', '추천', 'total_text', 'n_text', 'color_score']
mp = ST.rename(columns={'event_share': 'event_label_share', 'p_event': 'mean_p_event', '분위기': '분위기·시설'}).copy()
mp['color_score'] = S.score.values
mp = mp.sort_values('n_reviews', ascending=False)
vals = mp.loc[mp.n_reviews >= 10, 'color_score'].dropna()
breaks = [round(float(vals.quantile(q)), 2) for q in (0.2, 0.4, 0.6, 0.8)]
cell = lambda v: None if v is None or (isinstance(v, float) and math.isnan(v)) else (round(v, 6) if isinstance(v, float) else (int(v) if isinstance(v, np.integer) else v))
data = [[cell(r[c]) for c in cols] for _, r in mp.iterrows()]
(M / 'stores.js').write_text('window.STORES_COLS=' + json.dumps(cols, ensure_ascii=False) + ';\nwindow.SCORE_BREAKS=' + json.dumps(breaks) +
                             ';\nwindow.SCORE_META={"min_text_for_color": 5, "min_rev_for_breaks": 10};\nwindow.MAP_VIEW={"lat": 36.80, "lng": 127.05, "level": 8};\nwindow.STORES=' +
                             json.dumps(data, ensure_ascii=False) + ';\n', encoding='utf-8')
shutil.copy2(CODEX / '카카오맵_연동' / 'map' / 'config.js', M / 'config.js')
print('지도 데이터', len(data))
