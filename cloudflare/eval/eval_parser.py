"""파서 성능 측정: python eval/eval_parser.py <모델 또는 rules> [...]  (wrangler pages dev 가 8788 에서 DEBUG_PARSE=1 로 떠 있어야 함)
항목별 정확도와 전체 완전 일치율, 평균 시간을 낸다. 결과: eval/results_<모델>.json"""
import json, sys, time
from pathlib import Path
import requests
sys.path.insert(0, str(Path(__file__).resolve().parent))
import os
if os.environ.get('HOLDOUT') == '1':
    from parser_questions_holdout import Q
else:
    from parser_questions import Q

U = 'http://127.0.0.1:8788/api/parse-test'


def score(r, g):
    q, intent, sgg, dong, cat, want, avoid, styles, sort, deliv, ev, store = g
    c = r['cond']; rr = r['region_resolved']
    ok = {'intent': c['intent'] == intent}
    if intent == 'search':
        if sgg == 'OOS':
            ok['region'] = bool(r['out_of_scope'])
        else:
            # 동이 정답이면 동만 비교(시군구는 동에서 자동으로 채워짐), 아니면 시군구(앞부분 일치)와 '동 없음'을 비교
            ok['region'] = (rr.get('dong') == dong) if dong else ((sgg is None and not rr.get('sigungu') and not rr.get('dong')) or (sgg is not None and (rr.get('sigungu') or '').startswith(sgg) and not rr.get('dong')))
        ok['category'] = (c.get('category') or None) == cat
        ok['toppings'] = set(c['toppings_want']) == set(want) and set(c['toppings_avoid']) == set(avoid)
        ok['styles'] = set(c['pizza_style']) == set(styles)
        ok['sort'] = c['sort'] == sort
        ok['flags'] = bool(c.get('delivery_only')) == deliv and bool(c.get('exclude_event')) == ev
    elif intent == 'store':
        ok['store'] = bool(c.get('store_name')) and store in (c.get('store_name') or '')
    ok = {k: bool(v) for k, v in ok.items()}
    ok['exact'] = all(ok.values())
    return ok


for model in sys.argv[1:] or ['rules']:
    rows, t0 = [], time.time()
    for g in Q:
        r = requests.post(U, json={'message': g[0], 'model': model}, timeout=180).json()
        ok = score(r, g); rows.append({'q': g[0], 'ok': ok, 'cond': r['cond'], 'how': r['how'], 'err': r.get('err'), 'ms': r['ms']})
    keys = ['intent', 'region', 'category', 'toppings', 'styles', 'sort', 'flags', 'store', 'exact']
    acc = {k: round(100 * sum(x['ok'][k] for x in rows if k in x['ok']) / max(1, sum(k in x['ok'] for x in rows)), 1) for k in keys}
    ms = sorted(x['ms'] for x in rows)
    summary = {'model': model, 'n': len(rows), **acc, 'median_ms': ms[len(ms) // 2], 'ai_used': sum(x['how'] == 'ai' for x in rows)}
    print(json.dumps(summary, ensure_ascii=False))
    for x in rows:
        if not x['ok']['exact']:
            print('   X', x['q'], [k for k, v in x['ok'].items() if not v and k != 'exact'], {k: v for k, v in x['cond'].items() if v and k != 'cue'}, x['err'] or '')
    safe = model.replace('/', '_').replace('@', '')
    (Path(__file__).parent / (f'results_{safe}' + ('_holdout' if os.environ.get('HOLDOUT') == '1' else '') + '.json')).write_text(json.dumps({'summary': summary, 'rows': rows}, ensure_ascii=False, indent=1), encoding='utf-8')
