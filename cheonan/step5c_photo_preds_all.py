"""최종 수집본(cheonan_asan_pizza_reviews_all.csv, 2026-12-01)의 리뷰 사진 → 사진 모델 판정(사진 한 장씩).
가게 연결(카카오)은 나중에 하므로 (플랫폼, 가게명)으로 남긴다. 이미 판정한 사진(photo_preds.csv)은 다시 돌리지 않는다.
네이버 88곳 사진도 함께(가게 키 = 네이버 shop_key).
출력: data/cheonan/photo_preds_all.csv (플랫폼, 가게명, 출처, 사진, 리뷰글, 메뉴, is_pizza, pizza_score, topping_share)"""
import json, sys
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / '_pkgs55'), str(ROOT / '_pkgs'), str(ROOT)]
CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'
SRC = CODEX / '배달앱_리뷰수집'
N88 = Path(r'C:\Users\mingy\Downloads\천안아산_피자집88곳_종합_20261123')
OUT = ROOT / 'data' / 'cheonan'

done = {}
old = OUT / 'photo_preds.csv'
if old.exists():
    for _, r in pd.read_csv(old, encoding='utf-8-sig').iterrows():
        done[str(r['사진']).replace('/', '\\')] = r
jobs = []
d = pd.read_csv(SRC / 'cheonan_asan_pizza_reviews_all.csv', encoding='utf-8-sig', dtype=str)
for _, r in d.iterrows():
    if isinstance(r['사진파일'], str):
        for p in r['사진파일'].split(';'):
            p = p.strip()
            if p:
                jobs.append({'플랫폼': r['플랫폼'], '가게명': r['가게명'], '출처': r['플랫폼'], '사진': p, 'path': SRC / p,
                             '리뷰글': r['리뷰원문'] if isinstance(r['리뷰원문'], str) else '', '메뉴': r['주문메뉴'] if isinstance(r['주문메뉴'], str) else ''})
man = pd.read_csv(N88 / '04_사진' / 'manifest.csv', encoding='utf-8-sig', dtype=str)
for _, r in man.iterrows():
    jobs.append({'플랫폼': '네이버', '가게명': r['shop_key'], '출처': '네이버', '사진': r['image_file'], 'path': N88 / '04_사진' / r['image_file'],
                 '리뷰글': '', '메뉴': r['menu_mentions'] if isinstance(r['menu_mentions'], str) else ''})
todo = [j for j in jobs if j['사진'].replace('/', '\\') not in done]
print('photos', len(jobs), 'already', len(jobs) - len(todo), 'to run', len(todo), flush=True)

rows = []
for j in jobs:
    k = j['사진'].replace('/', '\\')
    if k in done:
        o = done[k]
        rows.append({x: j[x] for x in ('플랫폼', '가게명', '출처', '사진', '리뷰글', '메뉴')} |
                    {'is_pizza': int(o.is_pizza), 'pizza_score': o.pizza_score, 'topping_share': o.topping_share})
vs = None
for i, j in enumerate(todo, 1):
    p = j.pop('path')
    if not p.exists():
        continue
    if vs is None:
        from chatbot.vision import load_vision
        from PIL import Image
        vs = load_vision()
    try:
        r = vs.analyze(Image.open(p))
    except Exception as e:
        print('ERR', p.name, type(e).__name__, flush=True); continue
    rows.append({x: j[x] for x in ('플랫폼', '가게명', '출처', '사진', '리뷰글', '메뉴')} |
                {'is_pizza': int(bool(r.get('is_pizza'))), 'pizza_score': r.get('pizza_score'), 'topping_share': json.dumps(r.get('topping_share') or {}, ensure_ascii=False)})
    if i % 200 == 0:
        print(i, '/', len(todo), flush=True)
        pd.DataFrame(rows).to_csv(OUT / 'photo_preds_all.partial.csv', index=False, encoding='utf-8-sig')
pd.DataFrame(rows).to_csv(OUT / 'photo_preds_all.csv', index=False, encoding='utf-8-sig')
print('done', len(rows), flush=True)
