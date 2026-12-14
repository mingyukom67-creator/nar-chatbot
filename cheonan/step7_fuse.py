"""리뷰 내용으로 사진 모델 토핑 판정 보강(사진 한 장 단위).
같은 리뷰의 글·주문 메뉴(네이버 사진은 메뉴 언급)에
  - 그 재료가 나오고 '빼고·없이' 같은 말이 없으면 → 있음 (사진 모델이 놓쳤으면 '리뷰 보강')
  - 그 재료를 뺐다고 하면 → 없음 (사진 모델이 있다고 했으면 '리뷰로 정정')
  - 재료 이야기가 없으면 → 사진 모델 판정 그대로
입력: data/cheonan/photo_preds.csv (step5b)
출력: data/cheonan/photo_topping.csv·photo_shop.csv (step6 이 읽는 형식 + 보강 열), photo_fused.csv(사진별), 보강_요약.csv"""
import json, re
from collections import defaultdict
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
C = ROOT / 'data' / 'cheonan'
PRESENT = 0.01                                   # deploy 평가와 같은 기준: 토핑 면적 1% 이상이면 있음
VISION = {'페퍼로니·살라미': 'pepperoni', '올리브': 'olive', '버섯': 'mushroom', '피망·파프리카': 'pepper', '양파': 'onion', '햄': 'ham', '옥수수': 'corn',
          '불고기': '불고기', '새우': '쉬림프', '감자·웨지감자': '포테이토', '고구마·단호박': '고구마', '베이컨': '베이컨', '파인애플': '하와이안'}
WORDS = {'pepperoni': r'페퍼로니|페파로니|페페로니|살라미', 'olive': r'올리브', 'mushroom': r'버섯|머쉬룸|머시룸|양송이', 'pepper': r'피망|파프리카',
         'onion': r'양파|어니언', 'ham': r'햄(?!버거)', 'corn': r'옥수수|스위트콘|콘(?!비|소|크)', '불고기': r'불고기', '쉬림프': r'쉬림프|새우',
         '포테이토': r'포테이토|감자', '고구마': r'고구마', '베이컨': r'베이컨', '하와이안': r'하와이안|파인애플'}
ABSENT = r'빼고|빼 ?주|뺀|빼서|빠진|빠지|없이|없는|말고|제외|싫|안 ?들어|안 ?넣'
ITEMS = list(WORDS)


def text_says(text: str) -> dict:
    """{재료: 'yes'|'no'} — 재료 낱말부터 다음 재료 낱말 전까지 구간에 '빼고' 류가 있으면 no."""
    t = (text or '').lower()
    hits = sorted((m.start(), m.end(), k) for k, p in WORDS.items() for m in re.finditer(p, t))
    out = {}
    for i, (s, e, k) in enumerate(hits):
        seg = t[e:hits[i + 1][0]] if i + 1 < len(hits) else t[e:e + 15]
        v = 'no' if re.search(ABSENT, seg) else 'yes'
        if out.get(k) != 'no':
            out[k] = v
    return out


P = pd.read_csv(C / 'photo_preds.csv', encoding='utf-8-sig')
rows, stat = [], defaultdict(int)
for _, r in P.iterrows():
    vis = {VISION[n]: v for n, v in json.loads(r.topping_share).items() if n in VISION}
    said = text_says(f"{r['리뷰글'] if isinstance(r['리뷰글'], str) else ''} {r['메뉴'] if isinstance(r['메뉴'], str) else ''}")
    for it in ITEMS:
        v = vis.get(it, 0) >= PRESENT
        s = said.get(it)
        if not r.is_pizza:
            continue
        if s == 'no':
            f, how = False, '리뷰로 정정' if v else '둘 다 없음'
        elif s == 'yes':
            f, how = True, '둘 다 있음' if v else '리뷰 보강'
        else:
            f, how = v, '사진 모델' if v else '-'
        if s:                                     # 리뷰가 말한 재료에 대해 사진 모델이 맞혔는지(대략적인 점검용)
            stat[(it, 'review_' + s)] += 1
            stat[(it, 'review_' + s + '_vision_yes')] += int(v)
        rows.append({'kid': r.kid, '출처': r['출처'], '사진': r['사진'], 'item': it, 'vision': int(v), 'review': s or '', 'fused': int(f), 'how': how})
F = pd.DataFrame(rows)
F.to_csv(C / 'photo_fused.csv', index=False, encoding='utf-8-sig')

# 가게 단위
pz = P[P.is_pizza == 1].groupby('kid').size()
allp = P.groupby('kid').size()
pd.DataFrame({'store_key': allp.index, 'n_photos': allp.values, 'n_pizza': [int(pz.get(k, 0)) for k in allp.index]}) \
  .to_csv(C / 'photo_shop.csv', index=False, encoding='utf-8-sig')
g = F.groupby(['kid', 'item'])
T = pd.DataFrame({'n_present': g.fused.sum(), 'n_vision': g.vision.sum(),
                  'n_added': g.how.apply(lambda s: int((s == '리뷰 보강').sum())),
                  'n_removed': g.how.apply(lambda s: int((s == '리뷰로 정정').sum()))}).reset_index()
T['n_pizza'] = T.kid.map(pz).fillna(0).astype(int)
T = T[(T.n_present > 0) | (T.n_removed > 0)].rename(columns={'kid': 'store_key'})
T[['store_key', 'item', 'n_present', 'n_pizza', 'n_vision', 'n_added', 'n_removed']].to_csv(C / 'photo_topping.csv', index=False, encoding='utf-8-sig')

# 요약: 재료별로 리뷰가 '있다'고 한 사진 중 사진 모델이 찾은 비율(재현율 대략치), 리뷰가 '뺐다'고 한 사진 중 사진 모델이 있다고 한 비율(오검출 대략치)
summ = []
for it in ITEMS:
    y, n = stat[(it, 'review_yes')], stat[(it, 'review_no')]
    summ.append({'재료': it, '리뷰가_있다고_한_사진': y, '그중_사진모델도_있음': stat[(it, 'review_yes_vision_yes')],
                 '사진모델_일치율': round(stat[(it, 'review_yes_vision_yes')] / y, 3) if y else None,
                 '리뷰가_뺐다고_한_사진': n, '그중_사진모델은_있음': stat[(it, 'review_no_vision_yes')],
                 '보강된_사진': int((F[F.item == it].how == '리뷰 보강').sum()), '정정된_사진': int((F[F.item == it].how == '리뷰로 정정').sum()),
                 '사진모델만_있음': int(((F.item == it) & (F.how == '사진 모델')).sum())})
S = pd.DataFrame(summ)
S.to_csv(C / '보강_요약.csv', index=False, encoding='utf-8-sig')
print(S.to_string(index=False))
print('피자 사진', int(P.is_pizza.sum()), '/', len(P), '| 리뷰 보강', int((F.how == '리뷰 보강').sum()), '리뷰로 정정', int((F.how == '리뷰로 정정').sum()))
