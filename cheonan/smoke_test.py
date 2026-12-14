"""천안·아산 검색 빠른 점검(LLM 없이)."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / '_pkgs'), str(ROOT)]
from chatbot import search as S, agent as A

print('DB', S.DB, 'scope', S.SCOPE)
for c in [{'region': '불당동', 'toppings_want': ['pepperoni'], 'toppings_avoid': ['olive']},
          {'region': '두정동', 'category': '치킨', 'sort': '가격'},
          {'region': '아산 배방', 'category': '피자', 'exclude_event': True},
          {'region': '천안', 'pizza_style': ['고구마'], 'sort': '맛'},
          {'region': '강남', 'category': '피자'},
          {'region': '천안아산역', 'category': '피자'}]:
    r = S.search_stores(c)
    print('\n', c, '→', r.get('region'), 'n', r['n_match'], 'oos', r.get('out_of_scope'))
    for x in r['results'][:3]:
        print('  ', x['rank'], x['name'], x['score'], x['n_reviews'], x['platforms'], x.get('mentions'), x.get('photo'))
print(S.store_info('프레드피자'))
print(A.template_answer(S.search_stores({'region': '강남', 'category': '피자'})))
