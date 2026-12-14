"""리뷰 글에서 '치즈 많이', '토핑 푸짐' 같은 양(量) 조건의 근거를 가게별로 센다(2026-12-02).
사진 모델로는 치즈 양을 알 수 없어서, 배민·요기요·네이버 리뷰 글에 '치즈가 많아요/듬뿍' 같은 말이 몇 번 나오는지와
'치즈가 적어요/부족' 같은 반대 말이 몇 번 나오는지를 센다.
입력: 배달앱_리뷰수집/cheonan_asan_pizza_reviews_all.csv, 천안아산_피자집88곳_종합/03_리뷰/review_texts.csv, 공통 매장표 원본연결
출력: data/cheonan/text_attrs.csv (store_key, attr, pos, neg, n_text)"""
import re
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
CODEX = Path(r'C:\Users\mingy\OneDrive\바탕 화면\코덱스')
N88 = Path(r'C:\Users\mingy\Downloads\천안아산_피자집88곳_종합_20261123')
OUT = ROOT / 'data' / 'cheonan' / 'text_attrs.csv'

ADV = r'(?:정말|진짜|엄청|완전|너무|아주|되게|많이|꽉|넘|겁나|짱)?\s?'
ATTRS = {
    '치즈': (r'치즈[가는도를이]?\s?' + ADV + r'(?:많|듬뿍|풍부|가득|쭉|늘어|폭탄|넉넉|푸짐|미쳤|두툼|두껍|빵빵|팍팍|아낌없|실하)',
             r'치즈[가는도를이]?\s?(?:너무|좀|넘|조금|별로|거의|진짜)?\s?(?:적|부족|없었|없어|없네|안\s?느껴|조금밖|찔끔|모자|아끼|반도\s?안)'),
    '토핑푸짐': (r'토핑[이가은도을]?\s?' + ADV + r'(?:많|듬뿍|푸짐|가득|넉넉|풍성|실하|빵빵|아낌없|꽉|팍팍|두툼)',
              r'토핑[이가은도을]?\s?(?:너무|좀|넘|조금|별로|거의|진짜)?\s?(?:적|부족|빈약|부실|찔끔|모자|없었|없어|아끼)'),
}

L = pd.read_csv(CODEX / '카카오맵_연동' / '공통_매장표_천안아산_원본연결.csv', encoding='utf-8-sig', dtype=str)
d = pd.read_csv(CODEX / '배달앱_리뷰수집' / 'cheonan_asan_pizza_reviews_all.csv', encoding='utf-8-sig', dtype=str)
d = d.merge(L[['플랫폼', '가게명', 'store_id']].drop_duplicates(['플랫폼', '가게명']), on=['플랫폼', '가게명'], how='left')
parts = [pd.DataFrame({'store_key': d.store_id, 'text': d['리뷰원문'].fillna('')})]
nv = N88 / '03_리뷰' / 'review_texts.csv'
if nv.exists():
    r = pd.read_csv(nv, encoding='utf-8-sig', dtype=str)
    r = r.merge(L[L.source == '네이버'][['shop_key', 'store_id']].drop_duplicates('shop_key'), on='shop_key', how='left')
    parts.append(pd.DataFrame({'store_key': r.store_id, 'text': r['body'].fillna('')}))
T = pd.concat(parts, ignore_index=True)
T = T[T.store_key.notna() & (T.text.str.len() >= 5)]

rows = []
for attr, (pos, neg) in ATTRS.items():
    T['p'] = T.text.str.contains(pos, regex=True); T['n'] = T.text.str.contains(neg, regex=True) & ~T['p']
    g = T.groupby('store_key').agg(pos=('p', 'sum'), neg=('n', 'sum'), n_text=('text', 'size')).reset_index()
    g['attr'] = attr; rows.append(g)
R = pd.concat(rows)[['store_key', 'attr', 'pos', 'neg', 'n_text']]
R.to_csv(OUT, index=False, encoding='utf-8-sig')
for attr in ATTRS:
    x = R[R.attr == attr]
    print(attr, '근거 있는 가게', int((x.pos > 0).sum()), '/ 긍정 언급', int(x.pos.sum()), '부정 언급', int(x.neg.sum()))
print('저장:', OUT)
