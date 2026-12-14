"""챗봇용 SQLite DB 만들기 (원본 파일은 읽기만 한다).

입력
  ../카카오맵_연동/stores_geo.csv            가게 표 + 좌표
  ../리뷰종합점수_모델/매장별_평균총점.csv      가게별 종합점수·항목 점수
  ../카카오맵_연동/store_scores_text.csv      본문 있는 리뷰만의 평균 총점
  ../리뷰종합점수_모델/work/reviews.parquet    리뷰 본문(피자 가게의 토핑·메뉴 언급 집계에만 사용)
출력
  data/chatbot.sqlite3
    store(store_key, name, platforms, address, sido, sigungu, dong, lat, lng, geo_ok, n_reviews, n_text, avg_rating5,
          event_share, p_event, total_score, total_text, 맛·서비스·가격·분위기·재방문·추천, category, is_pizza)
    pizza_mention(store_key, item, kind, n_mention, n_text, share)   kind: topping | style
"""
import re, sqlite3, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CODEX = ROOT.parent
import pandas as pd, pyarrow.parquet as pq

t0 = time.time()
OUT = ROOT / 'data' / 'chatbot.sqlite3'
OUT.parent.mkdir(exist_ok=True)

# deploy(lemong)의 토핑 사전과 같은 정규식(rules.TOPPINGS) + 피자 종류
TOPPINGS = {
    'pepperoni': r'페퍼로니|페파로니|페페로니|살라미|pepperoni',
    'olive': r'올리브',
    'mushroom': r'버섯|머쉬룸|머시룸',
    'pepper': r'피망|파프리카',
    'onion': r'양파|어니언',
    'ham': r'햄(?!버거)',
    'corn': r'옥수수|스위트콘',
}
STYLES = {
    '포테이토': r'포테이토', '고구마': r'고구마', '불고기': r'불고기', '하와이안': r'하와이안|파인애플', '콤비네이션': r'콤비네이션|콤비',
    '마르게리타': r'마르게리[타따]', '쉬림프': r'쉬림프|새우', '베이컨': r'베이컨', '고르곤졸라': r'고르곤졸라', '시카고': r'시카고',
    '치즈': r'치즈', '바베큐': r'바베큐|bbq', '핫치킨': r'핫치킨|치킨피자', '트러플': r'트러플', '얇은 도우': r'씬|얇은 ?도우|도우가 얇', '두꺼운 도우': r'두꺼운 ?도우|도우가 두꺼|팬피자',
}
CATEGORIES = [  # (분류, 가게 이름 정규식) — 앞에 있는 것이 우선
    ('피자', r'피자|pizza|피제리아'), ('치킨', r'치킨|통닭|닭강정|bhc|bbq|교촌|굽네|자담'), ('마라탕', r'마라|훠궈'),
    ('족발·보쌈', r'족발|보쌈'), ('찜·탕', r'찜닭|아구찜|해물찜|곱도리|닭도리|감자탕|탕$'), ('중식', r'짜장|짬뽕|중화|반점|마라샹궈|중국'),
    ('일식', r'초밥|스시|돈까스|돈카츠|라멘|우동|이자카야|사케|덮밥|규동'), ('분식', r'떡볶이|김밥|분식|순대|라면'),
    ('카페·디저트', r'카페|커피|cafe|coffee|디저트|베이커리|빵|케이크|와플|마카롱|빙수|도넛|요거트|젤라또'),
    ('햄버거', r'버거|burger'), ('고기·구이', r'고기|삼겹|갈비|곱창|막창|구이|숯불|정육|한우'), ('회·해산물', r'횟집|회$|수산|해물|대게|조개|낙지|쭈꾸미|주꾸미'),
    ('샐러드·건강식', r'샐러드|포케|salad|도시락'), ('양식', r'파스타|스테이크|브런치|리조또'), ('아시안', r'쌀국수|베트남|태국|팟타이|인도|커리|카레|타코'),
    ('한식', r'국밥|백반|찌개|한식|비빔밥|냉면|칼국수|국수|죽|설렁탕|해장국|순두부|부대찌개|제육|불고기'), ('야식·주점', r'포차|술집|호프|주점|안주'),
]

s = pd.read_csv(CODEX / '카카오맵_연동' / 'stores_geo.csv', dtype={'business_number': str})
a = pd.read_csv(CODEX / '리뷰종합점수_모델' / '매장별_평균총점.csv')
tx = pd.read_csv(CODEX / '카카오맵_연동' / 'store_scores_text.csv')
a = a.rename(columns={'평균총점': 'total_score', '평균_맛': '맛', '평균_서비스': '서비스', '평균_가격': '가격', '평균_분위기·시설': '분위기',
                      '평균_재방문의사': '재방문', '평균_추천의사': '추천', '본문리뷰수': 'n_text_all'})
s = s.merge(a[['store_key', 'total_score', 'n_text_all', '맛', '서비스', '가격', '분위기', '재방문', '추천']], on='store_key', how='left')
s = s.merge(tx.rename(columns={'mean_total_text': 'total_text'}), on='store_key', how='left')

addr = s.address.fillna('').str.split()
SIDO = {'서울특별시': '서울', '부산광역시': '부산', '대구광역시': '대구', '인천광역시': '인천', '인천': '인천', '광주광역시': '광주', '대전광역시': '대전',
        '울산광역시': '울산', '세종특별자치시': '세종', '경기도': '경기', '강원특별자치도': '강원', '강원도': '강원', '충청북도': '충북', '충청남도': '충남',
        '전북특별자치도': '전북', '전라북도': '전북', '전라남도': '전남', '경상북도': '경북', '경상남도': '경남', '제주특별자치도': '제주'}
s['sido'] = addr.str[0].map(SIDO)
s['sigungu'] = addr.str[1].where(addr.str.len() > 1)
# 시 + 구 형태(예: 성남시 분당구)는 둘을 붙여 둔다
two = addr.str[2].fillna('').str.endswith('구') & addr.str[1].fillna('').str.endswith('시')
s.loc[two, 'sigungu'] = addr[two].str[1] + ' ' + addr[two].str[2]
s['dong'] = s.geo_matched.fillna('').str.extract(r'(\S+[동읍면가])\b', expand=False)


def category(name):
    n = str(name).lower()
    for c, pat in CATEGORIES:
        if re.search(pat, n):
            return c
    return '기타'


s['category'] = s.store_name.map(category)
s['is_pizza'] = s.store_name.fillna('').str.lower().str.contains('피자|pizza|피제리아').astype(int)
s['geo_ok'] = (s.geo_confidence == 'high').astype(int)
print('stores', len(s), 'pizza', s.is_pizza.sum(), round(time.time() - t0), flush=True)
print(s.category.value_counts().to_string(), flush=True)

# 피자 가게 리뷰의 토핑·종류 언급 집계
pizza_keys = set(s.loc[s.is_pizza == 1, 'store_key'])
pats = {**{k: ('topping', re.compile(v)) for k, v in TOPPINGS.items()}, **{k: ('style', re.compile(v)) for k, v in STYLES.items()}}
cnt, ntext = {}, {}
pf = pq.ParquetFile(CODEX / '리뷰종합점수_모델' / 'work' / 'reviews.parquet')
for g in range(pf.metadata.num_row_groups):
    df = pf.read_row_group(g, columns=['store_key', 'text']).to_pandas()
    df = df[df.store_key.isin(pizza_keys) & df.text.notna() & (df.text.str.len() > 0)]
    df['text'] = df.text.str.lower()
    for k, n in df.store_key.value_counts().items():
        ntext[k] = ntext.get(k, 0) + n
    for item, (kind, p) in pats.items():
        hit = df.loc[df.text.str.contains(p), 'store_key'].value_counts()
        for k, n in hit.items():
            cnt[(k, item)] = cnt.get((k, item), 0) + n
    print('row group', g + 1, '/', pf.metadata.num_row_groups, round(time.time() - t0), flush=True)
rows = [(k, item, pats[item][0], n, ntext.get(k, 0), n / ntext[k] if ntext.get(k) else None) for (k, item), n in cnt.items()]
pm = pd.DataFrame(rows, columns=['store_key', 'item', 'kind', 'n_mention', 'n_text', 'share'])

cols = ['store_key', 'store_name', 'platforms', 'address', 'sido', 'sigungu', 'dong', 'lat', 'lng', 'geo_ok', 'n_reviews', 'n_text', 'avg_rating5',
        'event_label_share', 'mean_p_event', 'total_score', 'total_text', '맛', '서비스', '가격', '분위기', '재방문', '추천', 'category', 'is_pizza']
st = s[cols].rename(columns={'store_name': 'name', 'event_label_share': 'event_share', 'mean_p_event': 'p_event'})
st['n_text'] = st.n_text.fillna(0).astype(int)
st['pizza_text'] = st.store_key.map(ntext).fillna(0).astype(int)

if OUT.exists():
    OUT.unlink()
con = sqlite3.connect(OUT)
st.to_sql('store', con, index=False)
pm.to_sql('pizza_mention', con, index=False)
con.executescript("""
CREATE UNIQUE INDEX store_pk ON store(store_key);
CREATE INDEX store_region ON store(sido, sigungu);
CREATE INDEX store_cat ON store(category);
CREATE INDEX pm_item ON pizza_mention(item, store_key);
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
""")
con.execute("INSERT INTO meta VALUES ('built_at', datetime('now'))")
con.commit(); con.close()
print('done', OUT, len(st), len(pm), round(time.time() - t0), flush=True)
