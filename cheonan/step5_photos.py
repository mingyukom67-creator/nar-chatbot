"""새 피자 사진(배민·요기요 리뷰 사진, 네이버 사진) → deploy 사진 모델 → 가게(카카오 장소)별 토핑 사진 근거.
사진은 읽기만 하고 숫자만 남긴다(네이버 사진은 앱 표시 금지 범위라 화면에 쓰지 않음).
출력: data/cheonan/photo_topping.csv (store_key, item, n_present, n_pizza), photo_shop.csv (store_key, n_photos, n_pizza)"""
import sys
from collections import defaultdict
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / '_pkgs55'), str(ROOT / '_pkgs'), str(ROOT)]
CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'   # 챗봇 폴더가 바탕 화면으로 옮겨져도
SRC = CODEX / '배달앱_리뷰수집'
N88 = Path(r'C:\Users\mingy\Downloads\천안아산_피자집88곳_종합_20261123')
OUT = ROOT / 'data' / 'cheonan'
from chatbot.vision import load_vision, VISION_TO_KEY, VISION_TO_STYLE
from PIL import Image

jobs = []          # (store_key, 사진 경로)
sm = pd.read_csv(OUT / 'store_map.csv', encoding='utf-8-sig', dtype=str)
pid = {(r['플랫폼'], r['가게명']): 'kakao:' + r['place_id'] for _, r in sm.iterrows()}
for f in ('baemin_pizza_reviews.csv', 'yogiyo_pizza_reviews.csv'):
    d = pd.read_csv(SRC / f, encoding='utf-8-sig', dtype=str)
    for _, r in d.iterrows():
        k = pid.get((r['플랫폼'], r['가게명']))
        if k and isinstance(r['사진파일'], str):
            jobs += [(k, SRC / p.strip()) for p in r['사진파일'].split(';') if p.strip()]
nk = pd.read_csv(OUT / 'naver_kakao.csv', encoding='utf-8-sig', dtype=str)
nmap = {r['shop_key']: 'kakao:' + r['kakao_id'] for _, r in nk.iterrows() if isinstance(r['kakao_id'], str)}
man = pd.read_csv(N88 / '04_사진' / 'manifest.csv', encoding='utf-8-sig', dtype=str)
for _, r in man.iterrows():
    if r['shop_key'] in nmap:
        jobs.append((nmap[r['shop_key']], N88 / '04_사진' / r['image_file']))
print('photos', len(jobs), flush=True)

vs = load_vision()
n_ph, n_pz, pres = defaultdict(int), defaultdict(int), defaultdict(int)
for i, (k, p) in enumerate(jobs, 1):
    if not p.exists():
        continue
    try:
        r = vs.analyze(Image.open(p))
    except Exception as e:
        print('ERR', p.name, type(e).__name__, flush=True); continue
    n_ph[k] += 1
    if r.get('is_pizza'):
        n_pz[k] += 1
        seen = set()
        for name, v in (r.get('topping_share') or {}).items():
            item = VISION_TO_KEY.get(name) or VISION_TO_STYLE.get(name)
            if item and v >= 0.01 and item not in seen:
                pres[(k, item)] += 1; seen.add(item)
    if i % 100 == 0:
        print(i, '/', len(jobs), flush=True)
pd.DataFrame([{'store_key': k, 'n_photos': n_ph[k], 'n_pizza': n_pz[k]} for k in n_ph]).to_csv(OUT / 'photo_shop.csv', index=False, encoding='utf-8-sig')
pd.DataFrame([{'store_key': k, 'item': it, 'n_present': n, 'n_pizza': n_pz[k]} for (k, it), n in pres.items()]).to_csv(OUT / 'photo_topping.csv', index=False, encoding='utf-8-sig')
print('done stores', len(n_ph), 'photos', sum(n_ph.values()), 'pizza', sum(n_pz.values()), flush=True)
