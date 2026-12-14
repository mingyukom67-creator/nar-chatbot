"""네이버 방문자 리뷰 본문(2,197개) → 종합점수 모델 입력. 지도(카카오)에 있는 83곳만."""
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
N88 = Path(r'C:\Users\mingy\Downloads\천안아산_피자집88곳_종합_20261123')
OUT = ROOT / 'data' / 'cheonan'
nk = pd.read_csv(OUT / 'naver_kakao.csv', encoding='utf-8-sig')
keep = set(nk.loc[nk['판정'].str.startswith('있음'), 'shop_key'])
r = pd.read_csv(N88 / '03_리뷰' / 'review_texts.csv', encoding='utf-8-sig')
r = r[r.shop_key.isin(keep)].copy()
r['review_text'] = r['body'].fillna('').astype(str)
r['별점'] = r['rating']
r[['shop_key', 'seq', '별점', 'ordered_item', 'review_text']].to_csv(OUT / 'naver_reviews_input.csv', index=False, encoding='utf-8-sig')
print(len(r), 'text', int((r.review_text.str.strip() != '').sum()))
