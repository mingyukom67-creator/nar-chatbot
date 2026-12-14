"""챗봇 한 차례: 문장 → (LLM) 조건 JSON → 검색 도구 → (LLM) 답변 → 근거 검사 → 실패 시 정형 답변.
deploy(lemong)의 설계를 따른다: LLM은 도구 결과에 있는 가게·숫자만 말하고, LLM이 실패하거나 꺼져 있으면 규칙 해석기로 돌아간다."""
from __future__ import annotations

import json
import re
import time

from . import search as S
from .llm import extract_json

PARSE_SYSTEM = """너는 배달 음식점 추천 챗봇의 '조건 추출기'다. 사용자 말을 아래 JSON 하나로만 바꿔라. 설명은 쓰지 마라.
{"intent": "search|store|other", "region": 지역 또는 null, "category": 분류 또는 null, "keyword": 메뉴 낱말 또는 null,
 "store_name": 가게 이름 또는 null, "toppings_want": [], "toppings_avoid": [], "pizza_style": [],
 "sort": "종합|맛|서비스|가격|분위기|재방문|추천|리뷰수", "exclude_event": true|false}
규칙:
- intent: 가게 추천·찾기=search, 특정 가게 정보 질문=store, 인사·잡담·기타=other
- region: 사용자가 말한 지역 그대로(예: "불당동", "천안 서북구", "아산 배방", "강남"). 없으면 null
- category는 다음 중 하나만: 피자, 치킨, 마라탕, 족발·보쌈, 찜·탕, 중식, 일식, 분식, 카페·디저트, 햄버거, 고기·구이, 회·해산물, 샐러드·건강식, 양식, 아시안, 한식, 야식·주점
- keyword: 분류에 없는 구체적 메뉴(예: 곱창, 쌀국수, 떡볶이, 초밥). 분류로 충분하면 null
- 피자 토핑은 영어 키만: pepperoni=페퍼로니, olive=올리브, mushroom=버섯, pepper=피망, onion=양파, ham=햄, corn=옥수수. 원하면 toppings_want, 빼달라·싫다면 toppings_avoid
- pizza_style: 포테이토, 고구마, 불고기, 하와이안, 콤비네이션, 마르게리타, 쉬림프, 베이컨, 고르곤졸라, 시카고, 치즈, 바베큐, 핫치킨, 트러플, 얇은 도우, 두꺼운 도우 중에서만
- sort: 맛있는=맛, 친절=서비스, 가성비·저렴=가격, 분위기·포장·위생=분위기, 또 시킬=재방문, 리뷰 많은=리뷰수, 그 밖=종합
- exclude_event: 리뷰 이벤트·광고성 리뷰를 빼달라거나 '진짜 리뷰'를 원하면 true
예시:
사용자: 두정동 근처 가성비 좋은 마라탕집 알려줘
{"intent":"search","region":"두정동","category":"마라탕","keyword":null,"store_name":null,"toppings_want":[],"toppings_avoid":[],"pizza_style":[],"sort":"가격","exclude_event":false}
사용자: 올리브 빼고 페퍼로니 많은 피자 어디가 좋아? 불당동이야
{"intent":"search","region":"불당동","category":"피자","keyword":null,"store_name":null,"toppings_want":["pepperoni"],"toppings_avoid":["olive"],"pizza_style":[],"sort":"종합","exclude_event":false}
사용자: 프레드피자 리뷰 어때?
{"intent":"store","region":null,"category":null,"keyword":null,"store_name":"프레드피자","toppings_want":[],"toppings_avoid":[],"pizza_style":[],"sort":"종합","exclude_event":false}"""

ANSWER_SYSTEM = """너는 배달 맛집 추천 도우미 '나르챗봇'이다. 아래 [검색 결과]에 있는 가게 이름과 숫자만 써서 한국어로 3~5문장 답한다.
- 결과에 없는 가게·숫자·메뉴·가격을 지어내지 않는다. 결과가 없으면 없다고 말하고 조건을 줄여 보라고 한다.
- '신선한', '유명한', '접근성이 좋은'처럼 결과에 근거가 없는 묘사는 쓰지 않는다. 점수가 높은 항목과 낮은 항목만 근거로 말한다.
- 점수는 리뷰로 계산한 0~100점 종합점수이고, 맛·서비스·가격 등은 그 항목을 언급한 리뷰의 평균 점수다.
- 피자 토핑 근거는 '사진 모델 추정'(피자 사진 중 그 토핑이 보인 장수)뿐이다. 이 값은 같은 리뷰 글·주문 메뉴로 보정한 것이다. 리뷰에서 토핑을 언급한 비율(%)은 말하지 않는다.
- '이벤트 리뷰'는 리뷰를 써 주면 음료·사이드를 주는 리뷰 이벤트로 쓴 리뷰다. 비율이 낮을수록 리뷰를 믿을 만하다는 뜻이고, 손님이 참여할 이벤트나 만족도의 근거로 소개하지 않는다. 30% 이상이면 리뷰 이벤트 참여 리뷰가 많아 점수를 감안해서 보라고 알려 준다.
- '네이버 키워드'는 네이버 방문자가 누른 평가 수, '피자 메뉴'는 네이버에 올라온 메뉴다. 있으면 한 가지쯤 근거로 써도 된다.
- 검색 결과가 '범위 밖'이면 지금은 그 범위(예: 천안·아산) 가게만 찾을 수 있다고 안내한다.
- 1~2곳을 골라 왜 좋은지 짧게 설명하고, 지도에서 위치를 볼 수 있다고 덧붙여도 된다. 목록 기호나 표 없이 자연스러운 문장으로 쓴다."""

OTHER_SYSTEM = """너는 배달 맛집 추천 도우미 '나르챗봇'이다. 가게 데이터 없이 답할 수 있는 인사·사용법 질문에만 2~3문장으로 답한다.
가게 이름이나 점수는 절대 말하지 않는다. 지역과 먹고 싶은 메뉴(또는 피자 토핑)를 알려 주면 추천해 줄 수 있다고 안내한다."""

KEYS = ['intent', 'region', 'category', 'keyword', 'store_name', 'toppings_want', 'toppings_avoid', 'pizza_style', 'sort', 'exclude_event', 'delivery_only']


# ---------- 규칙 해석기(LLM 없을 때·실패 시) ----------
TOPPING_RE = {'pepperoni': r'페퍼로니|페파로니|페페로니|살라미', 'olive': r'올리브', 'mushroom': r'버섯|머쉬룸', 'pepper': r'피망|파프리카',
              'onion': r'양파|어니언', 'ham': r'햄(?!버거)', 'corn': r'옥수수|스위트콘'}
ABSENT = r'빼고|빼 ?주|뺀|빼|빠진|빠지|없이|없는|말고|제외|싫|안 ?들어간|못 ?먹'
CAT_RE = [('피자', r'피자'), ('치킨', r'치킨|통닭'), ('마라탕', r'마라'), ('족발·보쌈', r'족발|보쌈'), ('찜·탕', r'찜닭|아구찜|곱도리|감자탕'),
          ('중식', r'중식|짜장|짬뽕|중국집'), ('일식', r'일식|초밥|스시|돈까스|라멘|우동'), ('분식', r'분식|떡볶이|김밥'),
          ('카페·디저트', r'카페|커피|디저트|빵|케이크'), ('햄버거', r'햄버거|버거'), ('고기·구이', r'고기|삼겹|갈비|곱창|막창'),
          ('회·해산물', r'회|해산물|해물'), ('샐러드·건강식', r'샐러드|포케|다이어트'), ('양식', r'파스타|스테이크|양식'),
          ('아시안', r'쌀국수|베트남|태국|커리|카레'), ('한식', r'한식|국밥|찌개|백반|냉면'), ('야식·주점', r'야식|술안주|포차')]
SORT_RE = [('가격', r'가성비|저렴|싼|가격'), ('서비스', r'친절|서비스'), ('분위기', r'분위기|포장|위생|깔끔'), ('재방문', r'재주문|또 시킬|재방문'),
           ('리뷰수', r'리뷰 많|인기'), ('맛', r'맛있|맛집|맛')]


def rule_parse(text: str) -> dict:
    t = text.lower()
    c = {k: None for k in KEYS}
    c.update(toppings_want=[], toppings_avoid=[], pizza_style=[], sort='종합', exclude_event=bool(re.search(r'이벤트|광고|진짜 리뷰|찐리뷰', t)))
    hits = sorted((m.start(), m.end(), k) for k, p in TOPPING_RE.items() for m in re.finditer(p, t))
    for i, (s, e, k) in enumerate(hits):
        seg = t[e:hits[i + 1][0]] if i + 1 < len(hits) else t[e:]
        (c['toppings_avoid'] if re.search(ABSENT, seg) else c['toppings_want']).append(k)
    c['pizza_style'] = [s for s in S.STYLES if s in t]
    c['category'] = next((k for k, p in CAT_RE if re.search(p, t)), None)
    if c['toppings_want'] or c['toppings_avoid'] or c['pizza_style']:
        c['category'] = '피자'
    c['sort'] = next((k for k, p in SORT_RE if re.search(p, t)), '종합')
    reg = S.resolve_region(re.sub(r'(역|근처|쪽|에서|에|인데|이야|사는데)\b', ' ', text))
    c['region'] = S.region_label(reg) or None
    c['intent'] = 'search' if (c['category'] or c['region'] or c['toppings_want']) else 'other'
    return c


def normalize(c: dict | None) -> dict | None:
    if not isinstance(c, dict):
        return None
    out = {k: c.get(k) for k in KEYS}
    for k in ('toppings_want', 'toppings_avoid', 'pizza_style'):
        v = out[k]
        out[k] = [str(x) for x in v] if isinstance(v, list) else ([str(v)] if isinstance(v, str) and v else [])
    for k in ('region', 'category', 'keyword', 'store_name'):
        if out[k] in ('', 'null', 'None', []):
            out[k] = None
        elif out[k] is not None:
            out[k] = str(out[k])
    cat = out['category']
    if cat is not None and cat not in S.CATEGORIES:     # '족발'→'족발·보쌈', '국밥' 같은 분류 밖 낱말은 메뉴 낱말로
        cat = cat.strip()
        hit = next((c for c in S.CATEGORIES if cat and (cat in c.split('·') or cat == c.replace('·', ''))), None)
        if hit:
            out['category'] = hit
        else:
            out['category'] = None
            if not out['keyword'] and 1 < len(cat) <= 8 and re.fullmatch(r'[가-힣 ]+', cat):
                out['keyword'] = cat
    # 작은 모델이 '불고기'·'고구마'를 메뉴 낱말이나 토핑 칸에, '페퍼로니'를 한글로 넣는 경우를 바로잡는다
    ko2key = {v: k for k, v in S.TOPPING_KO.items()}
    for side in ('toppings_want', 'toppings_avoid'):
        keep = []
        for x in out[side]:
            if x in S.TOPPING_KO:
                keep.append(x)
            elif x in ko2key:
                keep.append(ko2key[x])
            elif x in S.STYLES and side == 'toppings_want' and x not in out['pizza_style']:
                out['pizza_style'].append(x)
        out[side] = keep
    kw = out.get('keyword')
    if kw:
        k2 = kw.replace('피자', '').strip()
        if k2 in S.STYLES:
            out['pizza_style'] = list(dict.fromkeys(out['pizza_style'] + [k2])); out['keyword'] = None
        elif k2 in ko2key:
            out['toppings_want'] = list(dict.fromkeys(out['toppings_want'] + [ko2key[k2]])); out['keyword'] = None
        elif kw in ('피자', 'pizza'):
            out['keyword'] = None
    if out['toppings_want'] or out['toppings_avoid'] or out['pizza_style']:
        out['category'] = out['category'] or '피자'
    out['exclude_event'] = out['exclude_event'] in (True, 'true', 'True', 1)
    out['delivery_only'] = out.get('delivery_only') in (True, 'true', 'True', 1)
    if out['sort'] not in S.ASPECTS:
        out['sort'] = '종합'
    if out['intent'] not in ('search', 'store', 'other'):
        out['intent'] = 'search' if (out['category'] or out['region'] or out['keyword']) else 'other'
    return out


# ---------- 근거 검사 ----------
def numbers_in(obj) -> set[str]:
    nums = set(re.findall(r'\d+(?:\.\d+)?', json.dumps(obj, ensure_ascii=False)))
    for n in list(nums):                                        # 79.43 → 79.4, 79 같은 반올림·버림 표기 허용
        if '.' in n:
            f = float(n); nums |= {n.split('.')[0], str(round(f)), f'{f:.1f}', f'{f:.2f}', f'{int(f * 10) / 10:.1f}'}
    return nums


def _norm(s: str) -> str:
    return re.sub(r'[\s\-·_()]', '', s)


def guard(answer: str, tool: dict) -> list[str]:
    probs = []
    if not answer.strip():
        return ['빈 답변']
    known = {r['name'] for r in tool.get('results', [])}
    kn = {_norm(k) for k in known}
    for n in S.all_names() - known:
        if len(n) >= 4 and n in answer and not any(_norm(n) in k for k in kn):
            probs.append(f'결과에 없는 가게: {n}')
            if len(probs) > 3:
                break
    allowed = numbers_in(tool) | {str(i) for i in range(0, 11)} | {'30', '100'}
    for n in re.findall(r'\d+(?:\.\d+)?', answer.replace(',', '')):
        if n not in allowed:
            probs.append(f'결과에 없는 숫자: {n}')
    if re.search(r'https?://|[A-Za-z]{12,}', answer):
        probs.append('형식 이상')
    return probs


def tool_text(tool: dict) -> str:
    head = []
    for k, lab in (('region', '지역'), ('category', '분류'), ('keyword', '메뉴'), ('sort', '정렬')):
        if tool.get(k):
            head.append(f'{lab}={tool[k]}')
    if tool.get('toppings_want'):
        head.append('원하는 토핑=' + ','.join(tool['toppings_want']))
    if tool.get('toppings_avoid'):
        head.append('뺄 토핑=' + ','.join(tool['toppings_avoid']))
    if tool.get('pizza_style'):
        head.append('피자 종류=' + ','.join(tool['pizza_style']))
    if tool.get('exclude_event'):
        head.append('이벤트 리뷰 많은 곳 제외')
    if tool.get('delivery_only'):
        head.append('배달전문점(네이버 지도에 매장 없음)만')
    lines = ['조건: ' + (', '.join(head) or '없음') + (f" / 조건에 맞는 가게 {tool['n_match']}곳" if 'n_match' in tool else '')]
    for r in tool.get('results', []):
        a = r['aspects']
        s = (f"{r['rank']}. {r['name']} | {r['address']} | 종합 {r['score']}점 | 맛 {a['맛']} 서비스 {a['서비스']} 가격 {a['가격']} 분위기 {a['분위기']}"
             f" | 리뷰 {r['n_reviews']}개 | 별점 {round(r['avg_rating5'], 2) if r['avg_rating5'] is not None else '-'} | 이벤트 리뷰 {r['event_pct']}%({'적음: 리뷰 믿을 만함' if r['event_pct'] < 10 else '많음: 점수 감안 필요' if r['event_pct'] >= 30 else '보통'})")
        if r.get('photo'):
            s += ' | 사진 모델 추정 ' + ', '.join(f'{k} {v}' for k, v in r['photo'].items())
        if r.get('naver_keywords'):
            s += f" | 네이버 키워드 {r['naver_keywords']}"
        if r.get('pizza_menus'):
            s += f" | 피자 메뉴 {str(r['pizza_menus'])[:80]}"
        lines.append(s)
    if tool.get('out_of_scope'):
        lines.append(f"범위 밖: '{tool.get('region')}' 지역은 다루지 않음(지금은 {tool['out_of_scope']} 가게만 있음)")
    elif not tool.get('results'):
        lines.append('결과 없음')
    return '\n'.join(lines)


def template_answer(tool: dict) -> str:
    rs = tool.get('results', [])
    if tool.get('out_of_scope'):
        return f"지금은 {tool['out_of_scope']} 가게만 찾을 수 있어요. '{tool.get('region')}' 대신 천안·아산의 동네(예: 불당동, 두정동, 배방)로 물어봐 주세요."
    if not rs:
        return '조건에 맞는 가게를 찾지 못했어요. 지역을 넓히거나 조건을 줄여서 다시 물어봐 주세요.'
    cond = tool_text(tool).split('\n')[0].replace('조건: ', '')
    out = [f'조건({cond})으로 찾은 가게예요.']
    for r in rs[:3]:
        s = f"{r['rank']}. {r['name']} — 종합 {r['score']}점, 리뷰 {r['n_reviews']:,}개"
        if r.get('photo'):
            s += ' (사진 모델 추정: ' + ', '.join(f'{k} {v}' for k, v in r['photo'].items()) + ')'
        out.append(s)
    return '\n'.join(out)


# ---------- 한 차례 ----------
def run_tool(c: dict) -> dict:
    if c['intent'] == 'store' and (c.get('store_name') or c.get('keyword')):
        return S.store_info(c.get('store_name') or c.get('keyword'), c.get('region'))
    return S.search_stores(c)


def ask(question: str, llm=None, history: list[dict] | None = None, delivery_only: bool = False) -> dict:
    t0 = time.time(); timing = {}
    path = 'llm'
    cond = None
    ctx = ''
    if history:
        ctx = '이전 대화 조건: ' + json.dumps(history[-1].get('cond') or {}, ensure_ascii=False) + '\n(지역은 새 말에 없으면 이어 쓴다. 토핑·피자 종류·메뉴는 새 말에 나오면 이전 것을 버리고 새 것만 쓴다)\n'
    if llm is not None:
        try:
            r = llm.generate([{'role': 'system', 'content': PARSE_SYSTEM}, {'role': 'user', 'content': ctx + question}], max_new_tokens=160)
            timing['parse'] = round(r['seconds'], 2)
            cond = normalize(extract_json(r['text']))
        except Exception as e:  # LLM 오류가 서비스를 멈추지 않게
            timing['parse_error'] = type(e).__name__
    if cond is None:
        cond = rule_parse(question); path = 'rules'
    else:
        # 정렬 기준은 작은 모델이 자주 놓쳐서(실험: EXAONE 3.5 정렬 정확도 67.5%), 문장에 분명한 단서(가성비·친절 등)가 있으면 규칙 값을 쓴다
        rp0 = rule_parse(question)
        if rp0['sort'] != '종합':
            cond['sort'] = rp0['sort']
        if not cond.get('region') and rp0.get('region'):      # LLM 이 지역을 빠뜨리면(예: '아산 옥수수 피자') 규칙으로 찾은 지역을 쓴다
            cond['region'] = rp0['region']
    if history and cond['intent'] == 'search':
        # 이어 묻기: 새 질문에 토핑·피자 종류가 나오면 이전 것은 버리고 새 것만 쓴다
        # (예: '천안 고구마 피자' 다음 '페퍼로니 많이 올라간 피자' → 고구마가 남아 같은 결과가 나오던 문제)
        rp = rule_parse(question)
        prev = history[-1].get('cond') or {}
        if rp['toppings_want'] or rp['pizza_style']:
            cond['toppings_want'], cond['toppings_avoid'], cond['pizza_style'] = rp['toppings_want'], rp['toppings_avoid'], rp['pizza_style']
        elif rp['toppings_avoid']:       # '올리브 빠진 걸로'처럼 빼는 것만 말하면 이전에 원한 토핑은 그대로 두고 뺄 것만 바꾼다
            cond['toppings_want'] = [t for t in (prev.get('toppings_want') or []) if t not in rp['toppings_avoid']]
            cond['pizza_style'] = prev.get('pizza_style') or []
            cond['toppings_avoid'] = rp['toppings_avoid']
        if (rp['toppings_want'] or rp['pizza_style'] or rp['toppings_avoid']) and not cond.get('category'):
            cond['category'] = '피자'
        if not cond.get('region') and prev.get('region'):      # 지역을 다시 말하지 않으면 이전 지역을 이어 쓴다
            cond['region'] = prev['region']
    if delivery_only or re.search(r'배달 ?전문|배달만|매장 ?없는', question):
        cond['delivery_only'] = True
    if cond['intent'] == 'other':
        if llm is not None:
            r = llm.generate([{'role': 'system', 'content': OTHER_SYSTEM}, {'role': 'user', 'content': question}], max_new_tokens=160)
            ans = r['text']; timing['answer'] = round(r['seconds'], 2)
            if guard(ans, {'results': []}):
                ans = '안녕하세요, 배달 맛집 추천 도우미 나르챗봇이에요. 지역과 먹고 싶은 메뉴를 알려 주세요. 예: "두정동 가성비 치킨", "불당동 올리브 빼고 페퍼로니 많은 피자"'
        else:
            ans = '지역과 먹고 싶은 메뉴를 알려 주세요. 예: "두정동 가성비 치킨", "불당동 올리브 빼고 페퍼로니 많은 피자"'
        return {'answer': ans, 'path': path, 'cond': cond, 'tool': None, 'timing': timing, 'seconds': round(time.time() - t0, 2)}
    return _answer(question, cond, llm, path, timing, t0)


def ask_cond(cond: dict, llm=None) -> dict:
    """화면의 '조건으로 찾기' 입력란: 사용자가 고른 조건을 그대로 검색하고, 답변만 LLM 이 쓴다."""
    t0 = time.time()
    cond = normalize(dict(cond, intent='search'))
    question = describe_cond(cond)
    return _answer(question, cond, llm, 'form', {}, t0)


def describe_cond(c: dict) -> str:
    parts = [c.get('region'), c.get('category'), c.get('keyword')]
    if c.get('toppings_want'):
        parts.append(', '.join(S.TOPPING_KO.get(t, t) for t in c['toppings_want']) + ' 들어간')
    if c.get('toppings_avoid'):
        parts.append(', '.join(S.TOPPING_KO.get(t, t) for t in c['toppings_avoid']) + ' 빼고')
    if c.get('pizza_style'):
        parts.append(', '.join(c['pizza_style']))
    if c.get('sort') and c['sort'] != '종합':
        parts.append(f"{c['sort']} 좋은 순")
    if c.get('exclude_event'):
        parts.append('이벤트 리뷰 많은 곳 제외')
    return ' '.join(p for p in parts if p) + ' 가게 추천'


def _answer(question: str, cond: dict, llm, path: str, timing: dict, t0: float) -> dict:
    tool = run_tool(cond)
    ans = None; probs = []
    if not tool.get('results'):      # 결과가 없거나 범위 밖이면 LLM 에 맡기지 않는다(없는 가게를 지어내지 않게)
        return {'answer': template_answer(tool), 'path': path + '+template', 'cond': cond, 'tool': tool, 'timing': timing,
                'seconds': round(time.time() - t0, 2)}
    if llm is not None:
        try:
            r = llm.generate([{'role': 'system', 'content': ANSWER_SYSTEM},
                              {'role': 'user', 'content': f'[질문]\n{question}\n\n[검색 결과]\n{tool_text(tool)}'}], max_new_tokens=300)
            timing['answer'] = round(r['seconds'], 2)
            ans = r['text'].strip()
            probs = guard(ans, tool)
        except Exception as e:
            probs = [f'LLM 오류: {type(e).__name__}']
    if ans is None or probs:
        llm_ans = ans
        ans = template_answer(tool)
        path = path + '+template'
        return {'answer': ans, 'path': path, 'cond': cond, 'tool': tool, 'problems': probs, 'llm_answer': llm_ans,
                'timing': timing, 'seconds': round(time.time() - t0, 2)}
    return {'answer': ans, 'path': path, 'cond': cond, 'tool': tool, 'timing': timing, 'seconds': round(time.time() - t0, 2)}
