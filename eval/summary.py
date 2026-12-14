"""eval/results/*.json 요약. python eval/summary.py [--fails 모델]"""
import json, sys, statistics as st
from pathlib import Path

R = Path(__file__).resolve().parent / 'results'
sys.path.insert(0, str(R.parent.parent))
from eval.questions import HELD_OUT_FROM


def rescore(d):
    """저장된 조건으로 다시 채점(채점 규칙을 고쳐도 모델을 다시 돌리지 않게)."""
    from eval.bench import score_parse
    from eval.questions import Q
    from eval.bench import gold_cond
    from chatbot import agent as A
    for x, q in zip(d['items'], Q):
        x['cond'] = A.normalize(x['cond']) if x['cond'] else None
        x['parse_ok'] = score_parse(x['cond'], q)
        if 'answer' in x:
            tool = A.run_tool(A.normalize(gold_cond(q))) if q[1] != 'other' else {'results': []}
            x['guard'] = A.guard(x['answer'], tool)
    return d


def summarize(d):
    rescore(d)
    it = d['items']; n = len(it)
    f = lambda k, xs=it: round(100 * sum(x['parse_ok'][k] for x in xs) / max(1, len(xs)), 1)
    held = it[HELD_OUT_FROM:]
    ans = [x for x in it if 'guard' in x and 'n_results' in x]
    row = {'model': d['model'], 'params_b': d.get('params_b'), 'json%': f('valid_json'), 'intent%': f('intent'), 'region%': f('region'),
           'food%': f('food'), 'topping%': f('toppings'), 'sort%': f('sort'), 'event%': f('event'), 'exact%': f('exact'),
           'core%': round(100 * sum(all(x['parse_ok'][k] for k in ('valid_json', 'intent', 'region', 'food', 'toppings', 'event')) for x in it) / n, 1),
           'exact_heldout%': f('exact', held),
           'guard_pass%': round(100 * sum(not x['guard'] for x in ans) / max(1, len(ans)), 1) if ans else None,
           'uses_result%': round(100 * sum(x['uses_result'] for x in ans) / max(1, len(ans)), 1) if ans else None,
           'korean': round(st.mean(x['korean'] for x in ans), 3) if ans else None,
           'parse_s': round(st.median(x['parse_seconds'] for x in it), 2),
           'answer_s': round(st.median(x['answer_seconds'] for x in ans), 2) if ans else None,
           'tok_s': round(st.median(x['tok_per_s'] for x in ans), 1) if ans else None,
           'vram_gb': d.get('vram_peak_gb'), 'load_s': d.get('load_seconds')}
    return row


if __name__ == '__main__':
    if '--fails' in sys.argv:
        d = rescore(json.load(open(R / f"{sys.argv[sys.argv.index('--fails') + 1]}.json", encoding='utf-8')))
        for x in d['items']:
            bad = [k for k, v in x['parse_ok'].items() if not v and k != 'exact']
            if bad:
                print(x['q'], bad, json.dumps(x['cond'], ensure_ascii=False))
            if x.get('guard'):
                print('  GUARD', x['guard'], '|', x['answer'][:200])
        sys.exit()
    rows = []
    for p in sorted(R.glob('*.json')):
        d = json.load(open(p, encoding='utf-8'))
        if 'error' in d:
            print(d['model'], 'ERROR', d['error'][:200]); continue
        rows.append(summarize(d))
    keys = list(rows[0].keys())
    print('\t'.join(keys))
    for r in sorted(rows, key=lambda r: -r['exact%']):
        print('\t'.join(str(r[k]) for k in keys))
