"""새로 수집한 150개 (플랫폼, 가게) → 카카오맵 장소(있는 것만) → 좌표. 같은 장소의 배민·요기요 가게는 하나로 묶는다.
기존 지도 데이터(stores_geo.csv)의 천안·아산 가게와 같은 가게인지(이름 + 100m 이내)도 찾는다.
출력: data/cheonan/new_places.csv (place_id, 가게명, 주소, lat, lng, 카테고리, url, 플랫폼들, 매칭된 기존 store_key들)
      data/cheonan/store_map.csv  ((플랫폼, 수집 가게명) → place_id)"""
import json, math, re, time
from pathlib import Path
import pandas as pd, requests

ROOT = Path(__file__).resolve().parent.parent
CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'   # 챗봇 폴더가 바탕 화면으로 옮겨져도
OUT = ROOT / 'data' / 'cheonan'
key = json.loads((CODEX / '카카오맵_연동' / 'config.json').read_text(encoding='utf-8-sig'))['kakao_rest_key']
S = requests.Session(); S.headers['Authorization'] = f'KakaoAK {key}'

k = pd.read_csv(CODEX / '배달앱_리뷰수집' / 'kakao_store_check.csv', encoding='utf-8-sig')
k = k[k['카카오맵'].str.startswith('있음')].copy()          # 사용자 지시: 지도에 뜨지 않는 가게는 제외
k['place_id'] = k['카카오_URL'].str.extract(r'(\d+)$')[0]
print('카카오맵에 있는 (플랫폼,가게):', len(k), '장소:', k.place_id.nunique())


def place_xy(pid, name, addr):
    for q in (name, f"{name} {addr.split()[1] if len(addr.split()) > 1 else ''}"):
        for page in (1, 2, 3):
            r = S.get('https://dapi.kakao.com/v2/local/search/keyword.json', params={'query': q, 'page': page, 'size': 15}, timeout=10)
            time.sleep(0.25)
            if r.status_code != 200:
                break
            j = r.json()
            for d in j.get('documents', []):
                if d['id'] == pid:
                    return float(d['y']), float(d['x'])
            if j.get('meta', {}).get('is_end'):
                break
    r = S.get('https://dapi.kakao.com/v2/local/search/address.json', params={'query': addr}, timeout=10)   # 마지막 수단: 주소 좌표
    time.sleep(0.25)
    docs = r.json().get('documents', []) if r.status_code == 200 else []
    return (float(docs[0]['y']), float(docs[0]['x'])) if docs else (None, None)


places = []
for pid, g in k.groupby('place_id'):
    r0 = g.iloc[0]
    lat, lng = place_xy(pid, r0['카카오_장소명'], r0['카카오_주소'])
    places.append({'place_id': pid, 'name': r0['카카오_장소명'], 'address': r0['카카오_주소'], 'lat': lat, 'lng': lng,
                   'kakao_category': r0['카카오_카테고리'], 'url': r0['카카오_URL'], 'platforms': ','.join(sorted(set(g['플랫폼'])))})
    print(pid, r0['카카오_장소명'], lat, lng, flush=True)
P = pd.DataFrame(places)

# 기존 지도 데이터의 천안·아산 가게와 매칭(이름 핵심어 + 100m)
geo = pd.read_csv(CODEX / '카카오맵_연동' / 'stores_geo.csv')
geo = geo[geo.address.fillna('').str.contains('천안시|아산시') & (geo.geo_confidence == 'high')]


def core(s):
    s = re.sub(r'[\s\-·_()\[\]]', '', str(s)).lower()
    return re.sub(r'(천안|아산|충남)?\w{0,6}점$', '', s) or s


def dist(a, b, c, d):
    return 6371000 * 2 * math.asin(math.sqrt(math.sin(math.radians(c - a) / 2) ** 2 + math.cos(math.radians(a)) * math.cos(math.radians(c)) * math.sin(math.radians(d - b) / 2) ** 2))


matches = []
for _, p in P.iterrows():
    hit = []
    if p.lat is not None:
        cp = core(p['name'])
        for _, s in geo.iterrows():
            if abs(s.lat - p.lat) < 0.002 and abs(s.lng - p.lng) < 0.002 and dist(p.lat, p.lng, s.lat, s.lng) <= 100:
                cs = core(s.store_name)
                if cp[:3] and (cp[:3] in cs or cs[:3] in cp):
                    hit.append(s.store_key)
    matches.append(';'.join(hit))
P['old_store_keys'] = matches
P.to_csv(OUT / 'new_places.csv', index=False, encoding='utf-8-sig')
k[['플랫폼', '가게명', 'place_id']].to_csv(OUT / 'store_map.csv', index=False, encoding='utf-8-sig')
print('places', len(P), 'no xy', int(P.lat.isna().sum()), 'matched old', int((P.old_store_keys != '').sum()))
