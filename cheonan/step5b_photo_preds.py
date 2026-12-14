"""사진 한 장마다 사진 모델 판정을 저장한다(보강 단계 step7 이 다시 돌리지 않고 쓰도록).
사진과 같은 리뷰의 글·주문 메뉴(배민·요기요), 네이버 사진의 메뉴 언급(menu_mentions)을 함께 남긴다.
출력: data/cheonan/photo_preds.csv (kid, 출처, 사진, 리뷰글, 메뉴, is_pizza, pizza_score, topping_share(json))"""
import json, sys
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / '_pkgs55'), str(ROOT / '_pkgs'), str(ROOT)]
CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'
SRC = CODEX / '배달앱_리뷰수집'
N88 = Path(r'C:\Users\mingy\Downloads\천안아산_피자집88곳_종합_20261123')
OUT = ROOT / 'data' / 'cheonan'
from chatbot.vision import load_vision
from PIL import Image

jobs = []
sm = pd.read_csv(OUT / 'store_map.csv', encoding='utf-8-sig', dtype=str)
pid = {(r['플랫폼'], r['가게명']): 'kakao:' + r['place_id'] for _, r in sm.iterrows()}
for f in ('baemin_pizza_reviews.csv', 'yogiyo_pizza_reviews.csv'):
    d = pd.read_csv(SRC / f, encoding='utf-8-sig', dtype=str)
    for _, r in d.iterrows():
        k = pid.get((r['플랫폼'], r['가게명']))
        if k and isinstance(r['사진파일'], str):
            for p in r['사진파일'].split(';'):
                if p.strip():
                    jobs.append({'kid': k, '출처': r['플랫폼'], '사진': p.strip(), 'path': SRC / p.strip(),
                                 '리뷰글': r['리뷰원문'] if isinstance(r['리뷰원문'], str) else '', '메뉴': r['주문메뉴'] if isinstance(r['주문메뉴'], str) else ''})
nk = pd.read_csv(OUT / 'naver_kakao.csv', encoding='utf-8-sig', dtype=str)
nmap = {r['shop_key']: 'kakao:' + r['kakao_id'] for _, r in nk.iterrows() if isinstance(r['kakao_id'], str)}
man = pd.read_csv(N88 / '04_사진' / 'manifest.csv', encoding='utf-8-sig', dtype=str)
for _, r in man.iterrows():
    if r['shop_key'] in nmap:
        jobs.append({'kid': nmap[r['shop_key']], '출처': '네이버', '사진': r['image_file'], 'path': N88 / '04_사진' / r['image_file'],
                     '리뷰글': '', '메뉴': r['menu_mentions'] if isinstance(r['menu_mentions'], str) else ''})
print('photos', len(jobs), flush=True)

vs = load_vision()
rows = []
for i, j in enumerate(jobs, 1):
    p = j.pop('path')
    if not p.exists():
        continue
    try:
        r = vs.analyze(Image.open(p))
    except Exception as e:
        print('ERR', p.name, type(e).__name__, flush=True); continue
    rows.append(j | {'is_pizza': int(bool(r.get('is_pizza'))), 'pizza_score': r.get('pizza_score'),
                     'topping_share': json.dumps(r.get('topping_share') or {}, ensure_ascii=False)})
    if i % 200 == 0:
        print(i, '/', len(jobs), flush=True)
pd.DataFrame(rows).to_csv(OUT / 'photo_preds.csv', index=False, encoding='utf-8-sig')
print('done', len(rows), flush=True)
