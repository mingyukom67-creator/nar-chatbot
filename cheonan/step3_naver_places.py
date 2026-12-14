"""네이버 88곳(Downloads\천안아산_피자집88곳_종합_20261123) → 카카오맵에 있는지 확인. 사용자 지시: 지도에 안 뜨는 가게는 제외.
네이버 좌표 반경 300m 키워드 검색으로 같은 가게(상호 핵심어 일치)를 찾는다. 원본은 읽기만.
출력: data/cheonan/naver_kakao.csv (shop_key, place_id(네이버), 가게명, kakao_id, kakao_name, kakao_addr, lat, lng, kakao_url, kakao_category, 판정)"""
import json, re, time
from pathlib import Path
import pandas as pd, requests

ROOT = Path(__file__).resolve().parent.parent
CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'   # 챗봇 폴더가 바탕 화면으로 옮겨져도
N88 = Path(r'C:\Users\mingy\Downloads\천안아산_피자집88곳_종합_20261123')
OUT = ROOT / 'data' / 'cheonan'
key = json.loads((CODEX / '카카오맵_연동' / 'config.json').read_text(encoding='utf-8-sig'))['kakao_rest_key']
S = requests.Session(); S.headers['Authorization'] = f'KakaoAK {key}'


def kw(q, x, y, radius=300):
    for a in range(4):
        r = S.get('https://dapi.kakao.com/v2/local/search/keyword.json',
                  params={'query': q, 'x': x, 'y': y, 'radius': radius, 'sort': 'distance', 'size': 15}, timeout=10)
        time.sleep(0.25)
        if r.status_code == 200:
            return r.json().get('documents', [])
        time.sleep(2 ** a)
    return []


def core(s):
    s = re.sub(r'[\s\-·_()\[\]&.]', '', str(s)).lower()
    s = re.sub(r'(천안|아산|충남)', '', s)
    return re.sub(r'\w{0,6}점$', '', s) or s


def brand(name):
    n = re.sub(r'\s+', ' ', str(name)).strip()
    m = re.match(r'(.+?)\s*(천안|아산)?\s*(\S+점)$', n)
    return (m.group(1) if m else n).strip()


x = pd.read_csv(N88 / '가게목록_한눈에.csv', encoding='utf-8-sig')
rows = []
for _, s in x.iterrows():
    name, lat, lng = s['가게명'], s['위도'], s['경도']
    cands = kw(name, lng, lat) or kw(brand(name), lng, lat)
    pick, how = None, '없음'
    cn = core(name)
    for d in cands:
        if 'FD6' not in d.get('category_group_code', 'FD6') and '음식점' not in d.get('category_name', ''):
            continue
        cd = core(d['place_name'])
        if cd == cn or (len(cn) >= 2 and (cn in cd or cd in cn)):
            pick, how = d, '있음'; break
    if pick is None:     # 지점명만 다른 경우: 브랜드 핵심어 + 100m 이내
        cb = core(brand(name))
        for d in cands:
            if len(cb) >= 2 and cb in core(d['place_name']) and int(d.get('distance') or 9999) <= 100:
                pick, how = d, '있음(지점명이 다르게 등록)'; break
    rows.append({'shop_key': s['shop_key'], 'naver_place_id': s['place_id'], '가게명': name, '판정': how,
                 'kakao_id': pick['id'] if pick else None, 'kakao_name': pick['place_name'] if pick else None,
                 'kakao_addr': (pick.get('road_address_name') or pick.get('address_name')) if pick else None,
                 'lat': float(pick['y']) if pick else lat, 'lng': float(pick['x']) if pick else lng,
                 'kakao_url': pick['place_url'] if pick else None, 'kakao_category': pick['category_name'] if pick else None})
    print(name, '→', how, pick['place_name'] if pick else '', flush=True)
R = pd.DataFrame(rows)
R.to_csv(OUT / 'naver_kakao.csv', index=False, encoding='utf-8-sig')
print(R['판정'].value_counts().to_string())
