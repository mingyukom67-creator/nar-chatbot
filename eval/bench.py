"""한국어 LLM 후보 비교: 조건 추출 정확도, 답변 근거 준수, 속도, GPU 메모리.
사용: python eval/bench.py exaone4-1.2b kanana2-1.3b ...   (rules 는 LLM 없는 규칙 해석기 기준)
결과: eval/results/<모델>.json"""
import gc, json, os, sys, time, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 모델마다 맞는 transformers 버전이 달라 패키지 폴더를 고를 수 있게(앞쪽이 우선). kanana: _pkgs457, EXAONE 3.5: _pkgs55;_pkgs
sys.path[:0] = [str(ROOT / p) for p in os.environ.get('LEMONG_PKGS', '_pkgs').split(';')] + [str(ROOT)]
os.environ.setdefault('HF_HUB_OFFLINE', '1')
from chatbot import agent as A, search as S
from chatbot.llm import extract_json
from eval.questions import Q

OUT = ROOT / 'eval' / 'results'; OUT.mkdir(parents=True, exist_ok=True)
ALT = {'곱창': {'고기·구이'}, '쌀국수': {'아시안'}, '초밥': {'일식'}, '돈까스': {'일식', '돈가스'}, '분식': {'떡볶이'}, '중식': {'짬뽕', '중국집'},
       '한식': {'국밥'}, '찜·탕': {'찜닭'}, '고기·구이': {'삼겹살', '곱창'}, '회·해산물': {'회'}, '야식·주점': {'야식'}, '샐러드·건강식': {'샐러드'},
       '카페·디저트': {'디저트', '카페'}, '마라탕': {'마라탕'}, '햄버거': {'햄버거', '버거'}, '치킨': {'치킨'}, '피자': {'피자'}}


def reg(x):
    r = S.resolve_region(x); return (r['sido'], r['sigungu'], r['dong'])


def score_parse(c, q):
    _, intent, region, food, want, avoid, style, sort, ev = q
    if c is None:
        return {'valid_json': False, 'intent': False, 'region': False, 'food': False, 'toppings': False, 'sort': False, 'event': False, 'exact': False}
    ok = {'valid_json': True, 'intent': c['intent'] == intent}
    if intent == 'search':
        ok['region'] = reg(c['region']) == reg(region)
        got = {c['category'], c['keyword']} - {None}
        ok['food'] = food in got or bool(ALT.get(food, set()) & got) or any(food in g for g in got if g)
        ok['toppings'] = set(c['toppings_want']) == set(want) and set(c['toppings_avoid']) == set(avoid) and set(c['pizza_style']) == set(style)
        ok['sort'] = c['sort'] == sort
        ok['event'] = c['exclude_event'] == ev
    elif intent == 'store':
        ok['region'] = ok['toppings'] = ok['sort'] = ok['event'] = True
        ok['food'] = bool(c['store_name'] or c['keyword']) and (q[0].startswith((c['store_name'] or c['keyword'] or '#')[:4]))
    else:
        ok.update(region=True, food=True, toppings=True, sort=True, event=True)
    ok['exact'] = all(ok.values())
    return ok


def gold_cond(q):
    _, intent, region, food, want, avoid, style, sort, ev = q
    cat = food if food in S.CATEGORIES else None
    return {'intent': intent, 'region': region, 'category': cat, 'keyword': None if cat else food, 'store_name': q[0].split()[0] if intent == 'store' else None,
            'toppings_want': want, 'toppings_avoid': avoid, 'pizza_style': style, 'sort': sort, 'exclude_event': ev}


def korean_ratio(s):
    letters = [ch for ch in s if ch.isalpha()]
    return sum('가' <= ch <= '힣' for ch in letters) / max(1, len(letters))


def run(key):
    import torch
    rec = {'model': key, 'items': []}
    llm = None
    if key != 'rules':
        from chatbot.llm import HFChat, MODELS
        torch.cuda.empty_cache(); torch.cuda.reset_peak_memory_stats()
        try:
            llm = HFChat(key)
        except Exception as e:
            rec['error'] = f'{type(e).__name__}: {str(e)[:400]}'
            print(key, 'LOAD FAIL', rec['error'], flush=True)
            json.dump(rec, open(OUT / f'{key}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            return rec
        rec['hf_id'] = MODELS[key][0]; rec['params_b'] = round(llm.params / 1e9, 2); rec['load_seconds'] = llm.load_seconds
        rec['vram_weights_gb'] = round(torch.cuda.memory_allocated() / 2**30, 2)
        llm.generate([{'role': 'user', 'content': '안녕'}], max_new_tokens=8)    # 예열
    for q in Q:
        it = {'q': q[0]}
        # 1) 조건 추출
        if llm is None:
            c = A.rule_parse(q[0]); it['parse_seconds'] = 0.0
        else:
            r = llm.generate([{'role': 'system', 'content': A.PARSE_SYSTEM}, {'role': 'user', 'content': q[0]}], max_new_tokens=160)
            it['parse_raw'] = r['text']; it['parse_seconds'] = round(r['seconds'], 3); it['parse_tokens'] = r['new_tokens']
            c = A.normalize(extract_json(r['text']))
        it['cond'] = c; it['parse_ok'] = score_parse(c, q)
        # 2) 답변(같은 정답 조건의 검색 결과를 주고 비교: 조건 추출 실수와 분리)
        if llm is not None and q[1] != 'other':
            tool = A.run_tool(A.normalize(gold_cond(q)))
            r = llm.generate([{'role': 'system', 'content': A.ANSWER_SYSTEM},
                              {'role': 'user', 'content': f'[질문]\n{q[0]}\n\n[검색 결과]\n{A.tool_text(tool)}'}], max_new_tokens=300)
            ans = r['text'].strip()
            names = [x['name'] for x in tool['results']]
            it.update(answer=ans, answer_seconds=round(r['seconds'], 3), answer_tokens=r['new_tokens'],
                      tok_per_s=round(r['new_tokens'] / max(r['seconds'], 1e-6), 1),
                      guard=A.guard(ans, tool), uses_result=(any(n in ans for n in names) if names else ('없' in ans or '찾지' in ans)),
                      korean=round(korean_ratio(ans), 3), chars=len(ans), n_results=len(names))
        elif llm is not None:
            r = llm.generate([{'role': 'system', 'content': A.OTHER_SYSTEM}, {'role': 'user', 'content': q[0]}], max_new_tokens=160)
            it.update(answer=r['text'].strip(), answer_seconds=round(r['seconds'], 3), guard=A.guard(r['text'], {'results': []}),
                      korean=round(korean_ratio(r['text']), 3), chars=len(r['text']))
        rec['items'].append(it)
        print(key, q[0][:20], it['parse_ok']['exact'], it.get('guard'), it.get('answer_seconds'), flush=True)
    if llm is not None:
        rec['vram_peak_gb'] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
        del llm; gc.collect(); torch.cuda.empty_cache()
    json.dump(rec, open(OUT / f'{key}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return rec


if __name__ == '__main__':
    import traceback
    for k in sys.argv[1:]:
        try:
            run(k)
        except Exception as e:
            print(k, 'RUN FAIL', type(e).__name__, str(e)[:300], flush=True); traceback.print_exc()
            json.dump({'model': k, 'error': f'{type(e).__name__}: {str(e)[:400]}', 'items': []}, open(OUT / f'{k}.json', 'w', encoding='utf-8'), ensure_ascii=False)
            import torch; gc.collect(); torch.cuda.empty_cache()
