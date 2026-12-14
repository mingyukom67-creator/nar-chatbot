"""나르챗봇 Cloudflare 배포 묶음 만들기(올리기 전 단계). python cloudflare/build_cf.py
- functions/_lib/data.js : 가게 데이터(config.json 의 db, 지금은 공통 매장표 20261201 기반 325곳) + 토핑 사진 근거 + 네이버 정보
- public/ : 챗봇 화면(index.html), 개발자 화면(dev.html), 지도(map/ : 지도 작업의 Cloudflare 지도 파일 복사본)
비밀 값(카카오·네이버 키, config.json, 세션 키)은 넣지 않는다. 마지막에 비밀 값이 섞였는지 검사하고, 섞였으면 멈춘다."""
import json, re, shutil, sqlite3, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'
MAPCF = CODEX / '카카오맵_연동' / 'deploy_cf'          # 지도 작업이 Cloudflare 에 올린 지도(네이버 지도)
cfg = json.loads((ROOT / 'config.json').read_text(encoding='utf-8-sig'))
DB = ROOT / cfg['db']
PUB = HERE / 'public'

# ---------- 1) 가게 데이터 ----------
con = sqlite3.connect(DB); con.row_factory = sqlite3.Row
cols = {r[1] for r in con.execute('PRAGMA table_info(store)')}
photo = {}
for r in con.execute('SELECT store_key, n_pizza FROM photo_shop'):
    photo[r['store_key']] = {'n': r['n_pizza'], 'items': {}}
_pc = {r[1] for r in con.execute('PRAGMA table_info(photo_topping)')}
for r in con.execute('SELECT store_key, item, n_present, n_added, n_removed, ' + ('n_clf' if 'n_clf' in _pc else '0 AS n_clf') + ' FROM photo_topping'):
    if r['store_key'] in photo:
        photo[r['store_key']]['items'][r['item']] = [r['n_present'], r['n_added'] or 0, r['n_removed'] or 0, r['n_clf'] or 0]
F = ['name', 'address', 'sigungu', 'dong', 'lat', 'lng', 'platforms', 'n_reviews', 'n_text', 'avg_rating5', 'event_share', 'total_score', 'total_text',
     '맛', '서비스', '가격', '분위기', '재방문', '추천', 'category', 'is_pizza', 'delivery_only', 'kakao_url', 'naver_url', 'phone', 'top_keywords', 'pizza_menus']


def val(v):
    if isinstance(v, float):
        return None if v != v else round(v, 4)
    return v


# 리뷰 글 근거: '치즈 많이'·'토핑 푸짐' 언급 수(cheonan/step11_text_attrs.py)
textattr = {}
_ta = ROOT / 'data' / 'cheonan' / 'text_attrs.csv'
if _ta.exists():
    import csv
    for row in csv.DictReader(open(_ta, encoding='utf-8-sig')):
        if int(row['pos']) or int(row['neg']):
            textattr.setdefault(row['store_key'], {})[row['attr']] = [int(row['pos']), int(row['neg']), int(row['n_text'])]
stores = []
for r in con.execute('SELECT * FROM store'):
    s = {'key': r['store_key']}
    for f in F:
        s[f] = val(r[f]) if f in cols else None
    s['is_pizza'] = int(s['is_pizza'] or 0); s['delivery_only'] = int(s['delivery_only'] or 0)
    if r['store_key'] in textattr:
        s['text'] = textattr[r['store_key']]
    p = photo.get(r['store_key'])
    if p and p['n'] >= 1:
        s['photo'] = p
    stores.append(s)
sgg = sorted({s['sigungu'] for s in stores if s['sigungu']}, key=len, reverse=True)
dongs = sorted({s['dong'] for s in stores if s['dong']}, key=len, reverse=True)
built = (con.execute("SELECT value FROM meta WHERE key = 'built_at'").fetchone() or [None])[0]
cnt = lambda k: sorted(({'%s' % k: v, 'n': sum(1 for s in stores if s[k] == v)} for v in {s[k] for s in stores}), key=lambda x: -x['n'])
meta = {'stores': len(stores), 'pizza': sum(s['is_pizza'] for s in stores), 'with_photo': sum(1 for s in stores if 'photo' in s),
        'reviews': sum(s['n_reviews'] or 0 for s in stores), 'built_at': built, 'by_sigungu': cnt('sigungu'), 'by_category': cnt('category'),
        'delivery_only': sum(s['delivery_only'] for s in stores)}
(HERE / 'functions' / '_lib' / 'data.js').write_text(
    '// build_cf.py 가 만든 파일(손으로 고치지 마세요)\n'
    f'export const STORES = {json.dumps(stores, ensure_ascii=False)};\n'
    f'export const SIGUNGU = {json.dumps(sgg, ensure_ascii=False)};\n'
    f'export const DONGS = {json.dumps(dongs, ensure_ascii=False)};\n'
    f'export const META = {json.dumps(meta, ensure_ascii=False)};\n', encoding='utf-8')
print('가게', meta['stores'], '피자', meta['pizza'], '사진 근거', meta['with_photo'], '배달전문점', meta['delivery_only'])

# ---------- 2) 화면 ----------
if PUB.exists():
    shutil.rmtree(PUB)
(PUB / 'map').mkdir(parents=True)
chat = (ROOT / 'web' / 'chat.html').read_text(encoding='utf-8')
old = '    if (frame.getAttribute("src") !== url) frame.setAttribute("src", url);'
assert old in chat, 'chat.html 지도 탭 코드가 바뀌었습니다'
chat = chat.replace(old, """    url = "/map/";     // Cloudflare 판: 지도 탭은 같은 사이트의 네이버 지도(/map/). 가게 하나를 고르면 지도 안 검색칸에 이름을 넣어 그 가게로 이동
    if (frame.getAttribute("src") !== url) frame.setAttribute("src", url);
    var focusName = cards && cards.length === 1 ? cards[0].name : "";
    var doFocus = function () { try { var d = frame.contentDocument, q = d && d.getElementById("q"); if (!q) return; q.value = focusName; q.dispatchEvent(new Event("input"));
      if (focusName) setTimeout(function () { var it = d.querySelector("#results .item[data-i]"); if (it) it.click(); }, 600); } catch (e) {} };
    if (frame.contentDocument && frame.contentDocument.readyState === "complete" && frame.contentDocument.getElementById("q")) doFocus(); else frame.onload = doFocus;""")
(PUB / 'index.html').write_text(chat, encoding='utf-8')
shutil.copy2(ROOT / 'web' / 'dev.html', PUB / 'dev.html')
# 지도 파일: 지도 작업 폴더(카카오맵_연동/deploy_cf)가 있으면 거기서 가져오고 저장소용 사본(map_snapshot)도 새로 고친다.
# 저장소만 받은 PC에는 그 폴더가 없으므로 map_snapshot 을 쓴다. 지도 키가 든 config.js 는 사본에 넣지 않는다.
SNAP = HERE / 'map_snapshot'
if MAPCF.exists():
    SNAP.mkdir(exist_ok=True)
    for f in ('index.html', 'stores.js', '404.html'):
        if (MAPCF / f).exists():
            shutil.copy2(MAPCF / f, SNAP / f)
    if (MAPCF / 'lib').exists():
        shutil.copytree(MAPCF / 'lib', SNAP / 'lib', dirs_exist_ok=True)
    MAPSRC = MAPCF
else:
    MAPSRC = SNAP
    print('지도 작업 폴더가 없어 저장소의 지도 사본(map_snapshot)을 씁니다.')
for f in ('index.html', 'stores.js', 'config.js', '404.html'):
    if (MAPSRC / f).exists():
        shutil.copy2(MAPSRC / f, PUB / 'map' / f)
if not (PUB / 'map' / 'config.js').exists():
    import os
    nid = os.environ.get('NAVER_CLIENT_ID', '')
    (PUB / 'map' / 'config.js').write_text(f'window.NAVER_CLIENT_ID="{nid}";\nwindow.NAVER_KEY_PARAM="ncpKeyId";\nwindow.CHATBOT_URL="";\n', encoding='utf-8')
    if not nid:
        print('[알림] 네이버 지도 Client ID 가 없어 지도 그림은 안 뜹니다. 환경변수 NAVER_CLIENT_ID 를 넣고 다시 빌드하세요(가게 목록·필터는 동작).')
# 챗봇 안 지도 탭에서는 '챗봇으로 가기' 버튼이 필요 없으므로 복사본에서만 지운다(지도 작업 원본은 그대로)
_mi = PUB / 'map' / 'index.html'
if _mi.exists():
    _m = _mi.read_text(encoding='utf-8')
    _m2 = re.sub(r'\s*<a id="chatbotLink"[^>]*>.*?</a>', '', _m, count=1, flags=re.S)
    _m2 = _m2.replace('if (u && /^https?:', 'if (a && u && /^https?:')     # 버튼이 없어도 스크립트가 멈추지 않게
    # 정보창 '닫기': 네이버 지도가 정보창 안 클릭이 #map 까지 올라오지 못하게 막아서 안 닫혔음 → 캡처 단계에서 받기
    _a = 'if (e.target.classList && e.target.classList.contains("iw-close")) { e.preventDefault(); infowindow.close(); }\n    });'
    if _a in _m2:
        _m2 = _m2.replace(_a, 'if (e.target.closest && e.target.closest(".iw-close")) { e.preventDefault(); infowindow.close(); }\n    }, true);')
        print('지도 복사본의 닫기 버튼 고침')
    # 2026-12-02 사용자 요청: 나르챗봇 지도 탭에서는 '음식 분류' 버튼과 '피자 매장만' 칸을 숨김(요소는 남겨 스크립트가 깨지지 않게)
    _hide = '<style>#foodSel, #foodSel + .chk, label.chk:has(#pizzaOnly) { display:none !important; } .nar-hide { display:none !important; }</style>'
    _m2 = _m2.replace('<label>음식 분류</label>', '<label class="nar-hide">음식 분류</label>', 1)
    _m2 = _m2.replace('<label class="chk"><input id="pizzaOnly"', '<label class="chk nar-hide"><input id="pizzaOnly"', 1)
    _m2 = _m2.replace('</head>', _hide + '</head>', 1)
    _mi.write_text(_m2, encoding='utf-8')
    print('지도 복사본의 챗봇 버튼 제거:', _m2 != _m)
if (MAPSRC / 'lib').exists():
    shutil.copytree(MAPSRC / 'lib', PUB / 'map' / 'lib')
(PUB / '_headers').write_text("""/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  X-Frame-Options: SAMEORIGIN
  Permissions-Policy: geolocation=(), camera=(), microphone=()

/map/stores.js
  Cache-Control: public, max-age=300
""", encoding='utf-8')

# ---------- 3) 비밀 값 검사 ----------
secrets = []
for c in (CODEX / '카카오맵_연동' / 'config.json', ROOT / 'config.json'):
    if c.exists():
        for k, v in json.loads(c.read_text(encoding='utf-8-sig')).items():
            if isinstance(v, str) and len(v) >= 16 and re.search(r'key|secret|token|password', k, re.I) and 'client_id' not in k:
                secrets.append(v)
bad = []
for f in list(PUB.rglob('*')) + list((HERE / 'functions').rglob('*')):
    if f.is_file():
        t = f.read_text(encoding='utf-8', errors='ignore')
        bad += [f'{f.relative_to(HERE)}' for s in secrets if s in t]
if bad:
    print('[중지] 비밀 키가 들어 있는 파일:', sorted(set(bad))); sys.exit(1)
print('비밀 키 검사 통과(검사한 키', len(secrets), '개). 묶음:', PUB)
