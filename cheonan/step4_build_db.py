"""천안·아산 챗봇 DB: 기존 배민·쿠팡이츠 가게(천안·아산, 지도 좌표 확실) + 새 배민·요기요 리뷰 + 네이버 88곳 자료를 같은 가게끼리 합친다.
- 지도(카카오맵)에 없는 가게는 넣지 않는다(사용자 지시). 새 가게의 기준 키는 카카오 장소 ID(kakao:<id>).
- 같은 가게 판정: 카카오 장소 ID가 같거나, 기존 가게와 상호 핵심어가 같고 100m 이내.
- 점수 합치기: 기존 가게 평균(리뷰 수 가중) + 새 리뷰 하나하나의 종합점수를 리뷰 수로 가중 평균.
출력: data/cheonan.sqlite3 (store, pizza_mention, photo_shop, photo_topping), web/mapdata_cheonan/stores.js·config.js"""
import json, math, re, shutil, sqlite3
from collections import defaultdict
from pathlib import Path
import numpy as np, pandas as pd

ROOT = Path(__file__).resolve().parent.parent
CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'   # 챗봇 폴더가 바탕 화면으로 옮겨져도
N88 = Path(r'C:\Users\mingy\Downloads\천안아산_피자집88곳_종합_20261123')
C = ROOT / 'data' / 'cheonan'
OUT = ROOT / 'data' / 'cheonan.sqlite3'
ASP = ['맛', '서비스', '가격', '분위기', '재방문', '추천']
ASP_NEW = {'맛': '맛_점수', '서비스': '서비스_점수', '가격': '가격_점수', '분위기': '분위기·시설_점수', '재방문': '재방문의사_점수', '추천': '추천의사_점수'}
TOPPINGS = {'pepperoni': r'페퍼로니|페파로니|페페로니|살라미|pepperoni', 'olive': r'올리브', 'mushroom': r'버섯|머쉬룸|머시룸', 'pepper': r'피망|파프리카',
            'onion': r'양파|어니언', 'ham': r'햄(?!버거)', 'corn': r'옥수수|스위트콘'}
STYLES = {'포테이토': r'포테이토', '고구마': r'고구마', '불고기': r'불고기', '하와이안': r'하와이안|파인애플', '콤비네이션': r'콤비네이션|콤비',
          '마르게리타': r'마르게리[타따]', '쉬림프': r'쉬림프|새우', '베이컨': r'베이컨', '고르곤졸라': r'고르곤졸라', '시카고': r'시카고', '치즈': r'치즈',
          '바베큐': r'바베큐|bbq', '핫치킨': r'핫치킨|치킨피자', '트러플': r'트러플', '얇은 도우': r'씬|얇은 ?도우|도우가 얇', '두꺼운 도우': r'두꺼운 ?도우|도우가 두꺼|팬피자'}
PATS = {**{k: ('topping', re.compile(v)) for k, v in TOPPINGS.items()}, **{k: ('style', re.compile(v)) for k, v in STYLES.items()}}


def core(s):
    s = re.sub(r'[\s\-·_()\[\]&.]', '', str(s)).lower()
    s = re.sub(r'(천안|아산|충남)', '', s)
    return re.sub(r'\w{0,6}점$', '', s) or s


def dist(a, b, c, d):
    return 6371000 * 2 * math.asin(math.sqrt(math.sin(math.radians(c - a) / 2) ** 2 + math.cos(math.radians(a)) * math.cos(math.radians(c)) * math.sin(math.radians(d - b) / 2) ** 2))


def region(addr):
    t = str(addr).split()
    sgg = None
    if len(t) > 2 and t[1].endswith('시') and t[2].endswith('구'):
        sgg = f'{t[1]} {t[2]}'
    elif len(t) > 1:
        sgg = t[1]
    return sgg


# ---------- 1) 기존 가게(천안·아산) ----------
old_con = sqlite3.connect(ROOT / 'data' / 'chatbot.sqlite3'); old_con.row_factory = sqlite3.Row
old = pd.read_sql("SELECT * FROM store WHERE geo_ok = 1 AND (sigungu LIKE '천안시%' OR sigungu LIKE '아산시%')", old_con)
old_pm = pd.read_sql('SELECT * FROM pizza_mention', old_con)
old_pm = old_pm[old_pm.store_key.isin(set(old.store_key))]
print('기존 천안·아산 가게(좌표 확실):', len(old))

# 기존 자료 안의 같은 가게(플랫폼마다 상호 표기가 달라 따로 잡힌 것, 예: '냠냠숯불두마리치킨-천안두정점'과 '냠냠숯불두마리치킨 천안두정점')
# 상호 핵심어가 같고 100m 이내면 하나로. 대표 키는 리뷰가 가장 많은 가게
canon = {k: k for k in old.store_key}
ol = old.sort_values('n_reviews', ascending=False).reset_index(drop=True)
ol['core'] = ol['name'].map(core)
for i in range(len(ol)):
    a = ol.iloc[i]
    if canon[a.store_key] != a.store_key:
        continue
    for j in range(i + 1, len(ol)):
        b = ol.iloc[j]
        if canon[b.store_key] != b.store_key or abs(a.lat - b.lat) > 0.002 or abs(a.lng - b.lng) > 0.002:
            continue
        if a.core and a.core == b.core and dist(a.lat, a.lng, b.lat, b.lng) <= 100:
            canon[b.store_key] = a.store_key
print('기존 자료 안에서 합쳐진 중복:', sum(1 for k, v in canon.items() if k != v))

# ---------- 2) 새 카카오 장소(배민·요기요 83 + 네이버 83) ----------
P = pd.read_csv(C / 'new_places.csv', encoding='utf-8-sig', dtype={'place_id': str})
NK = pd.read_csv(C / 'naver_kakao.csv', encoding='utf-8-sig', dtype={'kakao_id': str, 'naver_place_id': str})
NK = NK[NK['판정'].str.startswith('있음')]
ent = {}
for _, p in P.iterrows():
    ent['kakao:' + p.place_id] = {'name': p['name'], 'address': p.address, 'lat': p.lat, 'lng': p.lng, 'kakao_url': p.url,
                                  'kakao_category': p.kakao_category, 'sources': set(p.platforms.split(','))}
for _, n in NK.iterrows():
    k = 'kakao:' + n.kakao_id
    e = ent.setdefault(k, {'name': n.kakao_name, 'address': n.kakao_addr, 'lat': n.lat, 'lng': n.lng, 'kakao_url': n.kakao_url,
                           'kakao_category': n.kakao_category, 'sources': set()})
    e['sources'].add('네이버'); e['naver_shop_key'] = n.shop_key; e['naver_place_id'] = n.naver_place_id
print('새 카카오 장소:', len(ent))

# 기존 가게와 같은 가게 찾기
old_to_ent = {}
for k, e in ent.items():
    ce = core(e['name'])
    near = old[(abs(old.lat - e['lat']) < 0.002) & (abs(old.lng - e['lng']) < 0.002)]
    for _, s in near.iterrows():
        cs = core(s['name'])
        if dist(e['lat'], e['lng'], s.lat, s.lng) <= 100 and ce[:3] and (ce[:3] in cs or cs[:3] in ce):
            old_to_ent.setdefault(canon[s.store_key], k)
print('기존 가게와 합쳐진 것:', len(old_to_ent))

# ---------- 3) 새 리뷰(점수 포함) ----------
NR = pd.read_csv(C / 'new_reviews_scored.csv', encoding='utf-8-sig')
SM = pd.read_csv(C / 'store_map.csv', encoding='utf-8-sig', dtype=str)
pmap = {(r['플랫폼'], r['가게명']): 'kakao:' + r['place_id'] for _, r in SM.iterrows()}
NR['key'] = [pmap.get((a, b)) for a, b in zip(NR['플랫폼'], NR['가게명'])]
NR = NR[NR.key.notna()].copy()
NR['text'] = NR.review_text.fillna('').astype(str)
NR['has_text'] = NR.text.str.strip() != ''
NR['menu'] = NR['주문메뉴'].fillna('').astype(str)
NV = pd.read_csv(C / 'naver_reviews_scored.csv', encoding='utf-8-sig')
nkey = {r.shop_key: 'kakao:' + r.kakao_id for _, r in NK.iterrows()}
NV['key'] = NV.shop_key.map(nkey)
NV = NV[NV.key.notna()].copy()
NV['text'] = NV.review_text.fillna('').astype(str); NV['has_text'] = NV.text.str.strip() != ''
NV['menu'] = NV.ordered_item.fillna('').astype(str); NV['플랫폼'] = '네이버'
R = pd.concat([NR, NV], ignore_index=True)
print('새 리뷰(지도에 있는 가게):', len(R), R.groupby('플랫폼').size().to_dict())

# ---------- 4) 가게별 합치기 ----------
rows = {}
oldi = old.set_index('store_key')
for sk, s in oldi.iterrows():
    k = old_to_ent.get(canon[sk], canon[sk])
    r = rows.setdefault(k, defaultdict(float)); r.setdefault('old_keys', [])
    r['old_keys'].append(sk)
    n, nt = float(s.n_reviews or 0), float(s.n_text or 0)
    r['n'] += n; r['nt'] += nt
    if s.total_score == s.total_score and s.total_score is not None: r['sum_all'] += s.total_score * n; r['w_all'] += n
    if s.total_text == s.total_text and s.total_text is not None: r['sum_text'] += s.total_text * nt; r['w_text'] += nt
    if s.avg_rating5 == s.avg_rating5 and s.avg_rating5 is not None: r['sum_rate'] += s.avg_rating5 * n; r['w_rate'] += n
    r['sum_ev'] += (s.event_share or 0) * n; r['sum_pev'] += (s.p_event or 0) * n
    for a in ASP:
        if s[a] == s[a] and s[a] is not None: r['asum_' + a] += s[a] * nt; r['aw_' + a] += nt
    r['platforms_old'] = s.platforms
for k, g in R.groupby('key'):
    r = rows.setdefault(k, defaultdict(float)); r.setdefault('old_keys', [])
    n = len(g); t = g[g.has_text]
    r['n'] += n; r['nt'] += len(t); r['n_new'] += n
    r['sum_all'] += g['총점'].sum(); r['w_all'] += n
    r['sum_text'] += t['총점'].sum(); r['w_text'] += len(t)
    rt = g['별점'].dropna(); r['sum_rate'] += rt.sum(); r['w_rate'] += len(rt)
    ev = g['이벤트확률'].fillna(0); r['sum_ev'] += ev.sum(); r['sum_pev'] += ev.sum()
    for a, col in ASP_NEW.items():
        v = g[col].dropna(); r['asum_' + a] += v.sum(); r['aw_' + a] += len(v)
    r['new_by_platform'] = g.groupby('플랫폼').size().to_dict()

# 네이버 부가 정보
x88 = pd.read_csv(N88 / '가게목록_한눈에.csv', encoding='utf-8-sig')
summ = pd.read_csv(N88 / '01_가게정보' / 'shop_summary.csv', encoding='utf-8-sig')
kwd = pd.read_csv(N88 / '03_리뷰' / 'review_keywords.csv', encoding='utf-8-sig')
kwd = kwd[kwd.kind == 'voted'].sort_values('count', ascending=False)
nx = x88.set_index('shop_key'); ns = summ.set_index('place_id')

out = []
for k, r in rows.items():
    e = ent.get(k)
    o = oldi.loc[r['old_keys'][0]] if r['old_keys'] else None
    name = e['name'] if e else o['name']
    addr = e['address'] if e else o['address']
    lat, lng = (e['lat'], e['lng']) if e else (o.lat, o.lng)
    srcs = set()
    PN = {'baemin': '배민', 'coupangeats': '쿠팡이츠', 'yogiyo': '요기요', 'ddangyo': '땡겨요'}
    for ok in r['old_keys']:              # 합쳐진 기존 가게 모두의 플랫폼
        srcs |= {PN.get(p, p) for p in str(oldi.loc[ok].platforms).split(',') if p}
    if e:
        srcs |= {'배민' if p == '배달의민족' else p for p in e['sources']}
    is_new = e is not None
    cat = '피자' if is_new else o.category
    row = {'store_key': k, 'name': name, 'address': addr, 'sido': '충남', 'sigungu': region(addr), 'dong': o['dong'] if o is not None else None,
           'lat': lat, 'lng': lng, 'geo_ok': 1, 'platforms': ','.join(sorted(srcs)),
           'n_reviews': int(r['n']), 'n_text': int(r['nt']), 'n_new_reviews': int(r.get('n_new', 0)),
           'avg_rating5': r['sum_rate'] / r['w_rate'] if r['w_rate'] else None,
           'event_share': r['sum_ev'] / r['n'] if r['n'] else 0, 'p_event': r['sum_pev'] / r['n'] if r['n'] else 0,
           'total_score': r['sum_all'] / r['w_all'] if r['w_all'] else None, 'total_text': r['sum_text'] / r['w_text'] if r['w_text'] else None,
           'category': cat, 'is_pizza': int(is_new or (o is not None and o.is_pizza == 1)),
           'kakao_url': e['kakao_url'] if e else None, 'old_store_keys': ';'.join(r['old_keys'])}
    for a in ASP:
        row[a] = r['asum_' + a] / r['aw_' + a] if r['aw_' + a] else None
    nsk = e.get('naver_shop_key') if e else None
    if nsk and nsk in nx.index:
        n = nx.loc[nsk]
        row.update(naver_url=n['네이버링크'], phone=n['전화'], hours=n['영업시간'] if n['영업시간'] == n['영업시간'] else None,
                   naver_rating=n['평점'] if n['평점'] == n['평점'] else None, naver_reviews=int(n['방문자리뷰수']) if n['방문자리뷰수'] == n['방문자리뷰수'] else None,
                   top_keywords=', '.join(f"{a}({int(b)})" for a, b in kwd[kwd.shop_key == nsk][['label', 'count']].head(4).values))
        pm = ns.loc[int(n['place_id'])]['피자메뉴'] if int(n['place_id']) in ns.index else None
        row['pizza_menus'] = str(pm)[:300] if isinstance(pm, str) else None
    out.append(row)
ST = pd.DataFrame(out)

# 동 이름이 없는 가게(새 카카오 장소는 도로명 주소뿐): 좌표 → 법정동(카카오 coord2regioncode). '불당동 피자' 같은 질문용
import requests, time
_key = json.loads((CODEX / '카카오맵_연동' / 'config.json').read_text(encoding='utf-8-sig'))['kakao_rest_key']
_cache = C / 'dong_cache.json'
dc = json.loads(_cache.read_text(encoding='utf-8')) if _cache.exists() else {}
for i in ST.index:          # 기존 dong 값은 도로명에서 잘못 뽑힌 것이 섞여 있어 모두 좌표로 다시 구한다
    k = f"{ST.at[i, 'lat']:.6f},{ST.at[i, 'lng']:.6f}"
    if k not in dc:
        r = requests.get('https://dapi.kakao.com/v2/local/geo/coord2regioncode.json', params={'x': ST.at[i, 'lng'], 'y': ST.at[i, 'lat']},
                         headers={'Authorization': f'KakaoAK {_key}'}, timeout=10)
        time.sleep(0.2)
        docs = r.json().get('documents', []) if r.status_code == 200 else []
        b = next((d for d in docs if d.get('region_type') == 'B'), None)
        dc[k] = b['region_3depth_name'] if b else None
    ST.at[i, 'dong'] = dc[k]
_cache.write_text(json.dumps(dc, ensure_ascii=False), encoding='utf-8')
print('동 이름 채움:', int(ST.dong.notna().sum()), '/', len(ST))

# 피자 토핑·종류 언급: 기존 집계 + 새 리뷰(본문 + 주문 메뉴)
cnt, den = defaultdict(int), defaultdict(int)
for _, m in old_pm.iterrows():
    k = old_to_ent.get(canon[m.store_key], canon[m.store_key])
    cnt[(k, m['item'])] += int(m.n_mention)
for sk in set(old_pm.store_key):
    k = old_to_ent.get(canon[sk], canon[sk])
    den[k] += int(old_pm[old_pm.store_key == sk].n_text.max())
R['blob'] = (R.text + ' ' + R.menu).str.lower()
R2 = R[R.blob.str.strip() != '']
for k, g in R2.groupby('key'):
    den[k] += len(g)
    for item, (kind, p) in PATS.items():
        c = int(g.blob.str.contains(p).sum())
        if c:
            cnt[(k, item)] += c
PM = pd.DataFrame([{'store_key': k, 'item': it, 'kind': PATS[it][0], 'n_mention': n, 'n_text': den[k], 'share': n / den[k] if den[k] else None}
                   for (k, it), n in cnt.items() if k in set(ST.store_key)])
ST['pizza_text'] = ST.store_key.map(den).fillna(0).astype(int)

if OUT.exists():
    OUT.unlink()
con = sqlite3.connect(OUT)
ST.to_sql('store', con, index=False)
PM.to_sql('pizza_mention', con, index=False)
ph = C / 'photo_shop.csv'
if ph.exists():
    ps = pd.read_csv(ph, encoding='utf-8-sig'); pt = pd.read_csv(C / 'photo_topping.csv', encoding='utf-8-sig')
    ps.assign(shop_name=ps.store_key)[['shop_name', 'store_key', 'n_photos', 'n_pizza']].to_sql('photo_shop', con, index=False)
    pt.assign(shop_name=pt.store_key, mean_share=None)[['shop_name', 'store_key', 'item', 'n_present', 'n_pizza', 'mean_share']].to_sql('photo_topping', con, index=False)
    print('사진 근거 가게:', len(ps))
con.executescript("""CREATE UNIQUE INDEX store_pk ON store(store_key); CREATE INDEX store_region ON store(sido, sigungu);
CREATE INDEX store_cat ON store(category); CREATE INDEX pm_item ON pizza_mention(item, store_key);
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT); INSERT INTO meta VALUES ('scope', '천안·아산'), ('built_at', datetime('now'));""")
con.commit(); con.close()
print('가게', len(ST), '피자', int(ST.is_pizza.sum()), '새 리뷰가 붙은 가게', int((ST.n_new_reviews > 0).sum()))
print(ST.sigungu.value_counts().to_string())

# ---------- 5) 지도 데이터(천안·아산) ----------
M = ROOT / 'web' / 'mapdata_cheonan'; M.mkdir(parents=True, exist_ok=True)
ST['color_score'] = np.where(ST.n_text >= 5, ST.total_text, ST.total_score)
cols = ['name', 'lat', 'lng', 'platforms', 'n_reviews', 'avg_rating5', 'event_label_share', 'mean_p_event', 'address', 'total_score',
        '맛', '서비스', '가격', '분위기·시설', '재방문', '추천', 'total_text', 'n_text', 'color_score']
mp = ST.rename(columns={'event_share': 'event_label_share', 'p_event': 'mean_p_event', '분위기': '분위기·시설'})
mp = mp.sort_values('n_reviews', ascending=False)
vals = mp.loc[mp.n_reviews >= 10, 'color_score'].dropna()
breaks = [round(float(vals.quantile(q)), 2) for q in (0.2, 0.4, 0.6, 0.8)]


def cell(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return round(v, 6) if isinstance(v, float) else (int(v) if isinstance(v, (np.integer,)) else v)


data = [[cell(r[c]) for c in cols] for _, r in mp.iterrows()]
(M / 'stores.js').write_text('window.STORES_COLS=' + json.dumps(cols, ensure_ascii=False) + ';\nwindow.SCORE_BREAKS=' + json.dumps(breaks) +
                             ';\nwindow.SCORE_META={"min_text_for_color": 5, "min_rev_for_breaks": 10};\nwindow.MAP_VIEW={"lat": 36.80, "lng": 127.05, "level": 8};\nwindow.STORES=' +
                             json.dumps(data, ensure_ascii=False) + ';\n', encoding='utf-8')
shutil.copy2(CODEX / '카카오맵_연동' / 'map' / 'config.js', M / 'config.js')
print('지도 데이터', len(data), '구간', breaks)
