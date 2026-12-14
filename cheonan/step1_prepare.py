"""천안·아산 새 리뷰(배민·요기요) 합치기 → 종합점수 모델 입력 파일. 원본 CSV는 읽기만."""
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'
SRC = CODEX / '배달앱_리뷰수집'
OUT = ROOT / 'data' / 'cheonan'
OUT.mkdir(parents=True, exist_ok=True)

b = pd.read_csv(SRC / 'baemin_pizza_reviews.csv', encoding='utf-8-sig')
y = pd.read_csv(SRC / 'yogiyo_pizza_reviews.csv', encoding='utf-8-sig')
d = pd.concat([b, y], ignore_index=True)
d['review_text'] = d['리뷰원문'].fillna('').astype(str)
d['rid'] = range(len(d))
cols = ['rid', '플랫폼', '가게명', '주소', '리뷰작성일', '날짜정밀도', '별점', '맛', '양', '배달', 'review_text', '주문메뉴', '사진파일']
d[cols].to_csv(OUT / 'new_reviews_input.csv', index=False, encoding='utf-8-sig')
print(len(d), 'text', int((d.review_text.str.strip() != '').sum()), d.groupby('플랫폼').가게명.nunique().to_dict())
