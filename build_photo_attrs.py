"""피자 사진 → (deploy 사진 모델) → 가게별 토핑 사진 근거. 사진은 읽기만 하고, DB에는 숫자만 남긴다(사진·경로는 저장하지 않음).
입력: C:\\Users\\mingy\\Downloads\\피자 + 외부요소 (파일 이름 '가게명_번호-해시.jpg')
출력: data/chatbot.sqlite3 의 photo_shop(shop_name, store_key, n_photos, n_pizza), photo_topping(shop_name, store_key, item, n_present, n_pizza, mean_share)
"""
import os, re, sqlite3, sys, time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / '_pkgs')); sys.path.insert(0, str(ROOT))
from chatbot.vision import load_vision, VISION_TO_KEY, VISION_TO_STYLE
from PIL import Image

SRC = Path(r'C:\Users\mingy\Downloads\피자 + 외부요소')
DB = ROOT / 'data' / 'chatbot.sqlite3'
PRESENT = 0.01           # deploy 평가와 같은 기준: 토핑 면적 1% 이상이면 있음

t0 = time.time()
vs = load_vision()
photos = sorted(p for p in SRC.rglob('*.jpg'))
seen, by_shop = set(), defaultdict(list)
for p in photos:
    shop = p.stem.split('_')[0].strip()
    key = p.stem.split('_', 1)[-1]
    if key in seen:          # 같은 사진이 여러 폴더에 있으면 한 번만
        continue
    seen.add(key)
    try:
        r = vs.analyze(Image.open(p))
    except Exception as e:
        print('ERR', type(e).__name__, str(e)[:120], flush=True); continue
    by_shop[shop].append(r)
    if len(seen) % 20 == 0:
        print(len(seen), '/', len(photos), round(time.time() - t0), flush=True)

con = sqlite3.connect(DB)
names = {re.sub(r'[\s\-·_()]', '', n): k for k, n in con.execute('SELECT store_key, name FROM store WHERE is_pizza = 1 OR category = \'치킨\' ORDER BY n_reviews')}
con.executescript('DROP TABLE IF EXISTS photo_shop; DROP TABLE IF EXISTS photo_topping;'
                  'CREATE TABLE photo_shop(shop_name TEXT, store_key TEXT, n_photos INT, n_pizza INT);'
                  'CREATE TABLE photo_topping(shop_name TEXT, store_key TEXT, item TEXT, n_present INT, n_pizza INT, mean_share REAL);')
matched = 0
for shop, rs in by_shop.items():
    pz = [r for r in rs if r.get('is_pizza')]
    sk = names.get(re.sub(r'[\s\-·_()]', '', shop))
    matched += sk is not None
    con.execute('INSERT INTO photo_shop VALUES (?,?,?,?)', (shop, sk, len(rs), len(pz)))
    agg = defaultdict(list)
    for r in pz:
        for name, v in (r.get('topping_share') or {}).items():
            item = VISION_TO_KEY.get(name) or VISION_TO_STYLE.get(name)
            if item:
                agg[item].append(v)
    for item, vals in agg.items():
        n_present = sum(v >= PRESENT for v in vals)
        con.execute('INSERT INTO photo_topping VALUES (?,?,?,?,?,?)', (shop, sk, item, n_present, len(pz), sum(vals) / len(pz)))
con.commit(); con.close()
print('shops', len(by_shop), 'matched to store table', matched, 'photos', len(seen), round(time.time() - t0), flush=True)
