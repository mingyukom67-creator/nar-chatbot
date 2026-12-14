"""피슐랭 DB 를 최종 수집본(2026-12-01) 기준으로 다시 만든다.
가게 목록·좌표·점수는 지도 작업의 공통 매장표(카카오맵_연동\공통_매장표_천안아산.csv, score_version 20261201)를 그대로 쓰고,
챗봇에만 필요한 것을 덧붙인다:
  - 토핑 사진 근거: photo_preds_all.csv(사진 모델 판정) + 같은 리뷰 글·주문 메뉴로 보정(step7 과 같은 규칙) → 원본연결 표로 store_id 에 연결
  - 네이버 키워드·피자 메뉴(네이버 88곳 자료), 동 이름(좌표 → 법정동)
  - unlisted(카카오·네이버 지도 둘 다 없음) 가게는 사용자 지시("지도에 안 뜨는 가게는 제외")대로 기본 제외(config exclude_unlisted=false 로 끌 수 있음)
출력: data/pishulaeng_20261201.sqlite3, web/mapdata_20261201/stores.js·config.js, data/cheonan/photo_fused_all.csv, 보강_요약_all.csv"""
import json, math, re, shutil, sqlite3, sys, time
from collections import defaultdict
from pathlib import Path
import numpy as np, pandas as pd, requests

ROOT = Path(__file__).resolve().parent.parent
CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'
MAPD = CODEX / '카카오맵_연동'
N88 = Path(r'C:\Users\mingy\Downloads\천안아산_피자집88곳_종합_20261123')
C = ROOT / 'data' / 'cheonan'
OUT = ROOT / 'data' / 'pishulaeng_20261201.sqlite3'
CFG = json.loads((ROOT / 'config.json').read_text(encoding='utf-8-sig'))
EXCLUDE_UNLISTED = CFG.get('exclude_unlisted', False)   # 2026-12-01 사용자: 지도에 없는 가게는 빼지 말고 '배달전문점'으로 따로 보기
_src = (ROOT / 'cheonan' / 'step7_fuse.py').read_text(encoding='utf-8')     # step7 과 같은 보정 규칙(정의 부분만 가져온다)
_ns = {'re': re}; exec(_src[_src.index('PRESENT = '):_src.index('\nP = pd.read_csv')], _ns)
text_says, VISION, ITEMS, PRESENT = _ns['text_says'], _ns['VISION'], _ns['ITEMS'], _ns['PRESENT']

S = pd.read_csv(MAPD / '공통_매장표_천안아산.csv', encoding='utf-8-sig')
L = pd.read_csv(MAPD / '공통_매장표_천안아산_원본연결.csv', encoding='utf-8-sig', dtype=str)
print('공통 매장표', len(S), 'score_version', S.score_version.value_counts().to_dict(), 'unlisted', int(S.unlisted.sum()))

# ---- 토핑 사진 근거(리뷰로 보정) ----
link = {(r['플랫폼'], r['가게명']): r['store_id'] for _, r in L.iterrows() if r['source'] != '네이버'}
link_nv = {r['shop_key']: r['store_id'] for _, r in L.iterrows() if r['source'] == '네이버' and isinstance(r['shop_key'], str)}
P = pd.read_csv(C / 'photo_preds_all.csv', encoding='utf-8-sig')
P['sid'] = [link_nv.get(g) if p == '네이버' else link.get((p, g)) for p, g in zip(P['플랫폼'], P['가게명'])]
print('사진', len(P), '가게 연결 안 됨', int(P.sid.isna().sum()))
P = P[P.sid.notna()]
# 보조 분류기(step10): 검증에서 정밀도 70% 이상·재현율 10% 이상이 나온 재료만 쓴다
CLF, CLF_THR = {}, {}
if (C / 'photo_clf_oof.csv').exists():
    rep = json.loads((C / 'photo_clf_report.json').read_text(encoding='utf-8'))
    use = [k for k, v in rep.items() if v.get('정밀도_분류기', 0) >= 0.7 and v.get('재현율_분류기', 0) >= 0.1]
    O = pd.read_csv(C / 'photo_clf_oof.csv', encoding='utf-8-sig')
    for k in use:
        CLF_THR[k] = rep[k]['기준값']; CLF[k] = dict(zip(O['사진'], O[k]))
    print('보조 분류기 쓰는 재료', CLF_THR)
rows, stat = [], defaultdict(int)
for _, r in P.iterrows():
    if not r.is_pizza:
        continue
    vis = {VISION[n]: v for n, v in json.loads(r.topping_share).items() if n in VISION}
    said = text_says(f"{r['리뷰글'] if isinstance(r['리뷰글'], str) else ''} {r['메뉴'] if isinstance(r['메뉴'], str) else ''}")
    for it in ITEMS:
        v = vis.get(it, 0) >= PRESENT; s = said.get(it)
        if s == 'no':
            f, how = False, '리뷰로 정정' if v else '둘 다 없음'
        elif s == 'yes':
            f, how = True, '둘 다 있음' if v else '리뷰 보강'
        else:
            cp = CLF.get(it, {}).get(r['사진'])
            if not v and cp is not None and cp == cp and cp >= CLF_THR[it]:
                f, how = True, '보조 분류기'
            else:
                f, how = v, '사진 모델' if v else '-'
        if s:
            stat[(it, s)] += 1; stat[(it, s + '_v')] += int(v)
        rows.append({'store_id': r.sid, '출처': r['출처'], '사진': r['사진'], 'item': it, 'vision': int(v), 'review': s or '', 'fused': int(f), 'how': how})
F = pd.DataFrame(rows); F.to_csv(C / 'photo_fused_all.csv', index=False, encoding='utf-8-sig')
pd.DataFrame([{'재료': it, '리뷰가_있다고_한_사진': stat[(it, 'yes')], '그중_사진모델도_있음': stat[(it, 'yes_v')],
               '리뷰가_뺐다고_한_사진': stat[(it, 'no')], '보강된_사진': int(((F.item == it) & (F.how == '리뷰 보강')).sum()),
               '정정된_사진': int(((F.item == it) & (F.how == '리뷰로 정정')).sum())} for it in ITEMS]).to_csv(C / '보강_요약_all.csv', index=False, encoding='utf-8-sig')
npz = P[P.is_pizza == 1].groupby('sid').size(); nall = P.groupby('sid').size()
PS = pd.DataFrame({'shop_name': nall.index, 'store_key': nall.index, 'n_photos': nall.values, 'n_pizza': [int(npz.get(k, 0)) for k in nall.index]})
g = F.groupby(['store_id', 'item'])
PT = pd.DataFrame({'n_present': g.fused.sum(), 'n_vision': g.vision.sum(), 'n_added': g.how.apply(lambda s: int((s == '리뷰 보강').sum())),
                   'n_removed': g.how.apply(lambda s: int((s == '리뷰로 정정').sum())), 'n_clf': g.how.apply(lambda s: int((s == '보조 분류기').sum()))}).reset_index().rename(columns={'store_id': 'store_key'})
PT = PT[(PT.n_present > 0) | (PT.n_removed > 0)]
PT['n_pizza'] = PT.store_key.map(npz).fillna(0).astype(int); PT['shop_name'] = PT.store_key; PT['mean_share'] = None
print('사진 근거 가게', len(PS), '| 리뷰 보강', int((F.how == '리뷰 보강').sum()), '정정', int((F.how == '리뷰로 정정').sum()), '보조 분류기', int((F.how == '보조 분류기').sum()))

# ---- 네이버 키워드·피자 메뉴 ----
summ = pd.read_csv(N88 / '01_가게정보' / 'shop_summary.csv', encoding='utf-8-sig').set_index('place_id')
x88 = pd.read_csv(N88 / '가게목록_한눈에.csv', encoding='utf-8-sig').set_index('shop_key')
kwd = pd.read_csv(N88 / '03_리뷰' / 'review_keywords.csv', encoding='utf-8-sig')
kwd = kwd[kwd.kind == 'voted'].sort_values('count', ascending=False)
nav = {}
for sk, sid in link_nv.items():
    if sk in x88.index:
        pid = int(x88.loc[sk]['place_id'])
        pm = summ.loc[pid]['피자메뉴'] if pid in summ.index else None
        nav[sid] = {'top_keywords': ', '.join(f'{l}({int(c)})' for l, c in kwd[kwd.shop_key == sk][['label', 'count']].head(4).values),
                    'pizza_menus': str(pm)[:300] if isinstance(pm, str) else None}

# ---- 동 이름 ----
key = json.loads((MAPD / 'config.json').read_text(encoding='utf-8-sig'))['kakao_rest_key']
cache = C / 'dong_cache.json'; dc = json.loads(cache.read_text(encoding='utf-8')) if cache.exists() else {}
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


def category(r):
    if r.is_pizza == 1:
        return '피자'
    t = f"{r.kakao_category} {r['name']}"
    for cat, pat in [('치킨', '치킨|통닭'), ('양식', '양식|파스타|이탈리|스테이크'), ('햄버거', '버거'), ('카페·디저트', '카페|디저트'), ('야식·주점', '호프|주점|포차')]:
        if re.search(pat, t):
            return cat
    return '기타'


g = lambda r, c: r[c] if c in r and r[c] == r[c] else None
ST = pd.DataFrame([{
    'store_key': r.store_id, 'name': r['name'], 'address': r.address, 'sido': '충남', 'sigungu': r.sigungu, 'dong': dongs[i],
    'lat': r.lat, 'lng': r.lng, 'geo_ok': 1, 'platforms': r.platforms, 'n_reviews': int(r.n_reviews), 'n_text': int(r.n_text),
    'avg_rating5': g(r, 'avg_rating5'), 'event_share': g(r, 'event_share') or 0, 'p_event': g(r, 'mean_p_event') or 0,
    'total_score': g(r, 'score_all'), 'total_text': g(r, 'score_text'), 'color_score': g(r, 'score'),
    '맛': g(r, '맛'), '서비스': g(r, '서비스'), '가격': g(r, '가격'), '분위기': g(r, '분위기·시설'), '재방문': g(r, '재방문'), '추천': g(r, '추천'),
    'category': category(r), 'is_pizza': int(r.is_pizza), 'kakao_url': g(r, 'kakao_url'), 'naver_url': g(r, 'naver_url'), 'phone': g(r, 'phone'),
    'hours': g(r, 'hours'), 'naver_rating': g(r, 'naver_rating'), 'unlisted': int(r.unlisted), 'delivery_only': int(r.delivery_only) if 'delivery_only' in r.index else int(r.naver_listed == 0), 'score_version': r.score_version,
    'top_keywords': nav.get(r.store_id, {}).get('top_keywords'), 'pizza_menus': nav.get(r.store_id, {}).get('pizza_menus'),
    'n_new_reviews': int(r.n_reviews), 'pizza_text': 0} for i, (_, r) in enumerate(S.iterrows())])
if EXCLUDE_UNLISTED:
    ST = ST[ST.unlisted == 0]
print('피슐랭 가게', len(ST), '피자', int(ST.is_pizza.sum()), '(지도 미등록 제외)' if EXCLUDE_UNLISTED else '')

if OUT.exists():
    OUT.unlink()
con = sqlite3.connect(OUT)
ST.drop(columns=['color_score']).to_sql('store', con, index=False)
pd.DataFrame(columns=['store_key', 'item', 'kind', 'n_mention', 'n_text', 'share']).to_sql('pizza_mention', con, index=False)   # 언급 비율은 쓰지 않음(사진 보정에만)
PS[PS.store_key.isin(set(ST.store_key))].to_sql('photo_shop', con, index=False)
PT[PT.store_key.isin(set(ST.store_key))][['shop_name', 'store_key', 'item', 'n_present', 'n_pizza', 'mean_share', 'n_vision', 'n_added', 'n_removed', 'n_clf']].to_sql('photo_topping', con, index=False)
con.executescript("""CREATE UNIQUE INDEX store_pk ON store(store_key); CREATE INDEX store_region ON store(sido, sigungu); CREATE INDEX store_cat ON store(category);
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT); INSERT INTO meta VALUES ('scope', '천안·아산 피자'), ('source', '공통_매장표_천안아산.csv 20261201'), ('built_at', datetime('now'));""")
con.commit(); con.close()

M = ROOT / 'web' / 'mapdata_20261201'; M.mkdir(parents=True, exist_ok=True)
cols = ['name', 'lat', 'lng', 'platforms', 'n_reviews', 'avg_rating5', 'event_label_share', 'mean_p_event', 'address', 'total_score',
        '맛', '서비스', '가격', '분위기·시설', '재방문', '추천', 'total_text', 'n_text', 'color_score', 'delivery_only']
mp = ST.rename(columns={'event_share': 'event_label_share', 'p_event': 'mean_p_event', '분위기': '분위기·시설'}).sort_values('n_reviews', ascending=False)
vals = mp.loc[mp.n_reviews >= 10, 'color_score'].dropna()
breaks = [round(float(vals.quantile(q)), 2) for q in (0.2, 0.4, 0.6, 0.8)]
cell = lambda v: None if v is None or (isinstance(v, float) and math.isnan(v)) else (round(v, 6) if isinstance(v, float) else (int(v) if isinstance(v, np.integer) else v))
data = [[cell(r[c]) for c in cols] for _, r in mp.iterrows()]
(M / 'stores.js').write_text('window.STORES_COLS=' + json.dumps(cols, ensure_ascii=False) + ';\nwindow.SCORE_BREAKS=' + json.dumps(breaks) +
                             ';\nwindow.SCORE_META={"min_text_for_color": 5, "min_rev_for_breaks": 10};\nwindow.MAP_VIEW={"lat": 36.80, "lng": 127.05, "level": 8};\nwindow.STORES=' +
                             json.dumps(data, ensure_ascii=False) + ';\n', encoding='utf-8')
shutil.copy2(MAPD / 'map' / 'config.js', M / 'config.js')
print('지도 데이터', len(data), '구간', breaks)
