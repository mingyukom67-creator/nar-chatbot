"""사진 모델 향상 2단계: 재료별 보조 분류기(DINOv2 특징 → 로지스틱 회귀).
정답(약한 라벨): 같은 리뷰의 글·주문 메뉴(step7 규칙)
  - 그 재료가 나오면 1
  - 주문 메뉴가 적혀 있는데 그 재료가 안 나오면 0 (메뉴가 없는 사진은 학습에서 뺌)
검증: 가게 단위 5겹 교차검증(같은 가게 사진이 학습·검증에 섞이지 않게). 같은 라벨로 기존 사진 모델(토핑 면적)과 비교.
출력: data/cheonan/photo_clf_oof.csv (사진별 교차검증 확률), photo_clf_report.json, photo_clf_models.npz(전체 데이터로 다시 학습한 계수)"""
import json, re
from pathlib import Path
import numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score, precision_recall_curve
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parent.parent
C = ROOT / 'data' / 'cheonan'
src = (ROOT / 'cheonan' / 'step7_fuse.py').read_text(encoding='utf-8')
ns = {'re': re}; exec(src[src.index('PRESENT = '):src.index('\nP = pd.read_csv')], ns)
text_says, VISION, ITEMS, PRESENT = ns['text_says'], ns['VISION'], ns['ITEMS'], ns['PRESENT']
INV = {}
for k, v in VISION.items():
    INV.setdefault(v, []).append(k)

Z = np.load(C / 'photo_feats.npz', allow_pickle=True)
P = pd.read_csv(C / 'photo_preds_all.csv', encoding='utf-8-sig')
P = P[P.is_pizza == 1].reset_index(drop=True).iloc[Z['idx']].reset_index(drop=True)
X = StandardScaler().fit_transform(Z['feats'])
groups = (P['플랫폼'] + '|' + P['가게명']).values
said = [text_says(f"{a if isinstance(a, str) else ''} {b if isinstance(b, str) else ''}") for a, b in zip(P['리뷰글'], P['메뉴'])]
has_menu = P['메뉴'].fillna('').str.strip().ne('').values
vis = [json.loads(t) for t in P.topping_share]
report, oof_all, models = {}, {'사진': P['사진'].values, '플랫폼': P['플랫폼'].values, '가게명': P['가게명'].values}, {}
for it in ITEMS:
    y = np.array([1 if s.get(it) == 'yes' else 0 if (s.get(it) == 'no' or has_menu[i]) else -1 for i, s in enumerate(said)])
    lab = y >= 0
    npos = int((y == 1).sum())
    vscore = np.array([max(v.get(n, 0) for n in INV[it]) for v in vis])
    oof = np.full(len(y), np.nan)
    if npos >= 15:
        gkf = GroupKFold(n_splits=5)
        for tr, te in gkf.split(X[lab], y[lab], groups[lab]):
            tri, tei = np.where(lab)[0][tr], np.where(lab)[0][te]
            m = LogisticRegression(C=0.05, class_weight='balanced', max_iter=2000).fit(X[tri], y[tri])
            oof[tei] = m.predict_proba(X[tei])[:, 1]
        # 라벨 없는 사진의 점수: 전체 라벨로 학습한 모델
        m = LogisticRegression(C=0.05, class_weight='balanced', max_iter=2000).fit(X[lab], y[lab])
        oof[~lab] = m.predict_proba(X[~lab])[:, 1]
        models[it] = np.concatenate([m.coef_[0], m.intercept_])
        yl, pl, vl = y[lab], oof[lab], vscore[lab]
        prec, rec, thr = precision_recall_curve(yl, pl)
        ok = np.where(prec[:-1] >= 0.7)[0]                       # 정밀도 70% 이상이 되는 가장 낮은 기준
        t = float(thr[ok[0]]) if len(ok) else 0.99
        vis_pos = vl >= PRESENT
        clf_pos = pl >= t
        report[it] = {'라벨_있는_사진': int(lab.sum()), '양성': npos,
                      'AUC_분류기': round(roc_auc_score(yl, pl), 3), 'AUC_기존사진모델': round(roc_auc_score(yl, vl), 3) if len(set(vl)) > 1 else None,
                      'AP_분류기': round(average_precision_score(yl, pl), 3), 'AP_기존사진모델': round(average_precision_score(yl, vl), 3),
                      '기준값': round(t, 3),
                      '재현율_기존사진모델': round(float((vis_pos & (yl == 1)).sum() / max(1, (yl == 1).sum())), 3),
                      '정밀도_기존사진모델': round(float((vis_pos & (yl == 1)).sum() / max(1, vis_pos.sum())), 3),
                      '재현율_분류기': round(float((clf_pos & (yl == 1)).sum() / max(1, (yl == 1).sum())), 3),
                      '정밀도_분류기': round(float((clf_pos & (yl == 1)).sum() / max(1, clf_pos.sum())), 3),
                      '재현율_합침': round(float(((clf_pos | vis_pos) & (yl == 1)).sum() / max(1, (yl == 1).sum())), 3),
                      '정밀도_합침': round(float(((clf_pos | vis_pos) & (yl == 1)).sum() / max(1, (clf_pos | vis_pos).sum())), 3)}
    else:
        report[it] = {'라벨_있는_사진': int(lab.sum()), '양성': npos, '비고': '양성 라벨이 적어 학습 안 함(기존 사진 모델만 씀)'}
    oof_all[it] = oof
    report[it]['기준값'] = report[it].get('기준값')
    print(it, report[it], flush=True)
pd.DataFrame(oof_all).to_csv(C / 'photo_clf_oof.csv', index=False, encoding='utf-8-sig')
(C / 'photo_clf_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
np.savez(C / 'photo_clf_models.npz', **models)
