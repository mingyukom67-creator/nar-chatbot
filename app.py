"""나르챗봇(레몽 챗봇) 서버: http://localhost:8000  (챗봇)  /  http://localhost:8000/map/  (지도)
카카오 지도 키가 http://localhost:8000 에 등록돼 있어서 같은 주소(8000)를 쓴다. 지도_실행.cmd 와 동시에 켜지 마세요.

python app.py [--model exaone3.5-2.4b] [--no-llm] [--no-vision]
"""
import argparse, io, json, os, sys, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# 모델마다 맞는 transformers 버전이 다르다(실험에서 확인): EXAONE 3.5 → 5.5(_pkgs55), Kanana → 4.57(_pkgs457), 그 밖 → 5.24(_pkgs)
_m = sys.argv[sys.argv.index('--model') + 1] if '--model' in sys.argv else \
    (json.loads((ROOT / 'config.json').read_text(encoding='utf-8')).get('model', 'exaone3.5-2.4b') if (ROOT / 'config.json').exists() else 'exaone3.5-2.4b')
_pk = '_pkgs55;_pkgs' if _m.startswith('exaone3.5') else '_pkgs457;_pkgs55;_pkgs' if _m.startswith('kanana') else '_pkgs'
sys.path[:0] = [str(ROOT / p) for p in os.environ.get('LEMONG_PKGS', _pk).split(';')] + [str(ROOT)]
os.environ.setdefault('HF_HUB_OFFLINE', '1')
from flask import Flask, jsonify, request, send_from_directory, abort

from chatbot import agent as A
from chatbot import search as S
from chatbot import accounts as ACC

# stores.js·config.js: 배포 폴더에서는 web/mapdata, 이 PC 개발 폴더에서는 지도 작업 폴더의 것을 그대로 읽는다
_CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'      # 챗봇 폴더가 바탕 화면으로 옮겨져도
_CFG0 = json.loads((ROOT / 'config.json').read_text(encoding='utf-8-sig')) if (ROOT / 'config.json').exists() else {}
MAP_DATA = ROOT / _CFG0['map_data'] if _CFG0.get('map_data') and (ROOT / _CFG0['map_data']).exists() else \
    ROOT / 'web' / 'mapdata' if (ROOT / 'web' / 'mapdata').exists() else _CODEX / '카카오맵_연동' / 'map'
CONFIG = json.loads((ROOT / 'config.json').read_text(encoding='utf-8')) if (ROOT / 'config.json').exists() else {}

app = Flask(__name__, static_folder=None)

# ---- 외부 공개용 접속 비밀번호(선택): config.json 의 "password" 또는 환경 변수 LEMONG_PASSWORD. 비우면 비밀번호 없음 ----
import hmac, secrets
from flask import session, redirect
PASSWORD = os.environ.get('LEMONG_PASSWORD') or CONFIG.get('password') or ''
# 세션 서명 키: 다시 켜도 로그인이 유지되도록 data/secret.key 에 한 번 만들어 둔다(공유 금지)
_SK = ROOT / 'data' / 'secret.key'
if not _SK.exists():
    _SK.write_text(secrets.token_hex(32), encoding='utf-8')
app.secret_key = os.environ.get('LEMONG_SECRET') or _SK.read_text(encoding='utf-8').strip()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 14)
REQUIRE_LOGIN = bool(CONFIG.get('require_login', False))     # true 면 로그인한 사람만 챗봇을 쓸 수 있다
ACC.init()
LOGIN_HTML = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>나르챗봇</title><style>body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#f6f7f9;
font-family:"Malgun Gothic","Apple SD Gothic Neo",sans-serif;color:#1f2328}form{background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:28px 24px;
width:min(340px,90vw)}h1{font-size:18px;margin:0 0 14px}input{width:100%;box-sizing:border-box;padding:12px;border:2px solid #c7d2fe;border-radius:10px;font-size:16px}
button{margin-top:12px;width:100%;padding:12px;border:0;border-radius:10px;background:#2563eb;color:#fff;font-size:15px;font-weight:700;cursor:pointer}
p{color:#b91c1c;font-size:13px;margin:8px 0 0}</style></head><body><form method="post" action="/gate"><h1>나르챗봇</h1>
<input type="password" name="pw" placeholder="접속 비밀번호" autofocus>__ERR__<button>들어가기</button></form></body></html>"""


@app.before_request
def require_login():
    if not PASSWORD or request.path == '/gate' or session.get('ok'):
        return None
    if request.path.startswith('/api/'):
        return jsonify({'error': '접속 비밀번호가 필요해요. 페이지를 새로 고침하세요.'}), 401
    return redirect('/gate')


@app.route('/gate', methods=['GET', 'POST'])
def gate():
    """사이트 전체 접속 비밀번호(config.json 의 password, 선택). 회원 로그인과는 별개."""
    if not PASSWORD:
        return redirect('/')
    if request.method == 'POST':
        if hmac.compare_digest(str(request.form.get('pw', '')), PASSWORD):
            session['ok'] = True
            return redirect('/')
        time.sleep(1)                       # 비밀번호 마구 넣어 보기를 늦춘다
        return LOGIN_HTML.replace('__ERR__', '<p>비밀번호가 맞지 않아요.</p>'), 401
    return LOGIN_HTML.replace('__ERR__', '')


# ---------- 회원(로그인·회원가입) ----------
def current_user():
    return ACC.get_user(session.get('uid'))


@app.get('/api/auth/me')
def auth_me():
    u = current_user()
    return jsonify({'user': u, 'require_login': REQUIRE_LOGIN})


@app.post('/api/auth/register')
def auth_register():
    b = request.get_json(force=True) or {}
    u, err = ACC.register(b.get('username'), b.get('password'))
    if not u:
        return jsonify({'error': err}), 400
    session['uid'] = u['id']; session.permanent = True
    return jsonify({'user': u, 'first_dev': u['role'] == 'dev'})


@app.post('/api/auth/login')
def auth_login():
    b = request.get_json(force=True) or {}
    u = ACC.login(b.get('username'), b.get('password'))
    if not u:
        time.sleep(1)                        # 마구 넣어 보기를 늦춘다
        return jsonify({'error': '아이디 또는 비밀번호가 맞지 않아요.'}), 401
    session['uid'] = u['id']; session.permanent = True
    return jsonify({'user': u})


@app.post('/api/auth/logout')
def auth_logout():
    session.pop('uid', None)
    return jsonify({'ok': True})


# ---------- 찜(가고 싶다) ----------
@app.get('/api/bookmarks')
def bm_list():
    u = current_user()
    if not u:
        return jsonify({'error': '로그인이 필요해요.'}), 401
    return jsonify({'items': ACC.bookmarks(u['id'])})


@app.post('/api/bookmarks')
def bm_add():
    u = current_user()
    if not u:
        return jsonify({'error': '찜하려면 로그인해 주세요.'}), 401
    ACC.add_bookmark(u['id'], request.get_json(force=True) or {})
    return jsonify({'items': ACC.bookmarks(u['id'])})


@app.delete('/api/bookmarks/<path:store_key>')
def bm_del(store_key):
    u = current_user()
    if not u:
        return jsonify({'error': '로그인이 필요해요.'}), 401
    ACC.remove_bookmark(u['id'], store_key)
    return jsonify({'items': ACC.bookmarks(u['id'])})


# ---------- 개발자 화면(역할 dev 만) ----------
def dev_only():
    u = current_user()
    return u if u and u['role'] == 'dev' else None


@app.get('/dev')
def dev_page():
    if not dev_only():
        return redirect('/?login=dev')
    return send_from_directory(ROOT / 'web', 'dev.html')


@app.get('/api/dev/overview')
def dev_overview():
    if not dev_only():
        return jsonify({'error': '개발자만 볼 수 있어요.'}), 403
    con = S.connect()
    one = lambda q: con.execute(q).fetchone()[0]
    data = {'db': str(S.DB.name), 'scope': S.SCOPE, 'stores': one('SELECT COUNT(*) FROM store'), 'pizza': one('SELECT COUNT(*) FROM store WHERE is_pizza = 1'),
            'with_photo': one("SELECT COUNT(*) FROM photo_shop WHERE store_key IS NOT NULL") if con.execute("SELECT 1 FROM sqlite_master WHERE name='photo_shop'").fetchone() else 0,
            'reviews': one('SELECT SUM(n_reviews) FROM store'),
            'built_at': (con.execute("SELECT value FROM meta WHERE key = 'built_at'").fetchone() or [None])[0],
            'by_sigungu': [dict(r) for r in con.execute('SELECT sigungu, COUNT(*) AS n FROM store GROUP BY sigungu ORDER BY n DESC')],
            'by_category': [dict(r) for r in con.execute('SELECT category, COUNT(*) AS n FROM store GROUP BY category ORDER BY n DESC')]}
    con.close()
    return jsonify({'stats': ACC.stats(), 'data': data,
                    'model': {'name': STATE['model'], 'llm': STATE['llm'] is not None, 'require_login': REQUIRE_LOGIN, 'map_data': str(MAP_DATA.name)}})


@app.get('/api/dev/queries')
def dev_queries():
    if not dev_only():
        return jsonify({'error': '개발자만 볼 수 있어요.'}), 403
    return jsonify({'items': ACC.recent_queries(int(request.args.get('limit', 100)))})


@app.get('/api/dev/users')
def dev_users():
    if not dev_only():
        return jsonify({'error': '개발자만 볼 수 있어요.'}), 403
    return jsonify({'items': ACC.list_users()})


@app.post('/api/dev/users/<int:uid>/role')
def dev_set_role(uid):
    if not dev_only():
        return jsonify({'error': '개발자만 바꿀 수 있어요.'}), 403
    err = ACC.set_role(uid, (request.get_json(force=True) or {}).get('role'))
    return (jsonify({'error': err}), 400) if err else jsonify({'items': ACC.list_users()})


@app.post('/api/dev/search-test')
def dev_search_test():
    """조건 JSON 을 그대로 검색 도구에 넣어 결과·LLM 입력 글을 본다(LLM 은 부르지 않음)."""
    if not dev_only():
        return jsonify({'error': '개발자만 쓸 수 있어요.'}), 403
    cond = A.normalize(dict(request.get_json(force=True) or {}, intent='search'))
    tool = A.run_tool(cond)
    return jsonify({'cond': cond, 'tool_text': A.tool_text(tool), 'results': tool.get('results', []), 'n_match': tool.get('n_match')})
STATE = {'llm': None, 'model': None, 'vision': None, 'vision_error': None}
LOCK = threading.Lock()          # GPU 생성은 한 번에 하나씩


@app.get('/')
def index():
    return send_from_directory(ROOT / 'web', 'chat.html')


@app.get('/map/')
def map_page():
    return send_from_directory(ROOT / 'web', 'map.html')


@app.get('/map/<path:name>')
def map_data(name):
    if name not in ('stores.js', 'config.js'):
        abort(404)
    if name == 'config.js' and not (MAP_DATA / 'config.js').exists():
        # 저장소에는 지도 키가 든 config.js 를 올리지 않음 → 환경변수 값(없으면 빈 값)으로 대신. 키가 없으면 지도 그림 없이 목록만 보인다.
        js = (f'window.KAKAO_JS_KEY="{os.environ.get("KAKAO_JS_KEY", "")}";\n'
              f'window.NAVER_CLIENT_ID="{os.environ.get("NAVER_CLIENT_ID", "")}";\nwindow.NAVER_KEY_PARAM="ncpKeyId";\nwindow.CHATBOT_URL="";\n')
        return app.response_class(js, mimetype='application/javascript')
    return send_from_directory(MAP_DATA, name)


@app.get('/static/<path:name>')
def static_file(name):
    return send_from_directory(ROOT / 'web', name)


@app.get('/api/status')
def status():
    return jsonify({'model': STATE['model'], 'llm': STATE['llm'] is not None, 'vision': STATE['vision'] is not None or STATE['vision_error'] is None and not ARGS.no_vision,
                    'vision_error': STATE['vision_error']})


@app.post('/api/chat')
def chat():
    body = request.get_json(force=True) or {}
    msg = str(body.get('message', '')).strip()[:500]
    if not msg:
        return jsonify({'error': '빈 메시지'}), 400
    hist = body.get('history') or []
    u = current_user()
    if REQUIRE_LOGIN and not u:
        return jsonify({'error': '로그인한 뒤에 쓸 수 있어요.', 'need_login': True}), 401
    with LOCK:
        r = A.ask(msg, STATE['llm'], hist[-3:], bool(body.get('delivery_only')))
    ACC.log_query(u['id'] if u else None, 'chat', msg, r)
    cards = (r.get('tool') or {}).get('results') or []
    return jsonify({'answer': r['answer'], 'path': r['path'], 'cond': r['cond'], 'cards': cards, 'seconds': r['seconds'],
                    'n_match': (r.get('tool') or {}).get('n_match')})


@app.post('/api/search')
def search_form():
    """조건 입력란에서 고른 조건으로 바로 찾기."""
    body = request.get_json(force=True) or {}
    cond = {k: body.get(k) for k in ('region', 'category', 'keyword', 'toppings_want', 'toppings_avoid', 'pizza_style', 'sort', 'exclude_event', 'delivery_only')}
    u = current_user()
    if REQUIRE_LOGIN and not u:
        return jsonify({'error': '로그인한 뒤에 쓸 수 있어요.', 'need_login': True}), 401
    with LOCK:
        r = A.ask_cond(cond, STATE['llm'])
    ACC.log_query(u['id'] if u else None, 'form', A.describe_cond(r['cond']), r)
    cards = (r.get('tool') or {}).get('results') or []
    return jsonify({'answer': r['answer'], 'path': r['path'], 'cond': r['cond'], 'cards': cards, 'seconds': r['seconds'],
                    'n_match': (r.get('tool') or {}).get('n_match'), 'question': A.describe_cond(r['cond'])})


def get_vision():
    if STATE['vision'] is None and STATE['vision_error'] is None:
        try:
            import torch
            if not torch.cuda.is_available():
                raise RuntimeError('사진 분석은 NVIDIA GPU 가 있는 PC 에서만 돼요')
            from chatbot.vision import load_vision
            STATE['vision'] = load_vision()
        except Exception as e:
            STATE['vision_error'] = f'{type(e).__name__}: {e}'
    return STATE['vision']


@app.post('/api/photo')
def photo():
    if ARGS.no_vision:
        return jsonify({'error': '사진 분석이 꺼져 있어요(--no-vision).'}), 400
    f = request.files.get('photo')
    if not f:
        return jsonify({'error': '사진 파일이 없어요.'}), 400
    from PIL import Image
    try:
        img = Image.open(io.BytesIO(f.read()))
    except Exception:
        return jsonify({'error': '이미지 파일을 읽지 못했어요.'}), 400
    with LOCK:
        vs = get_vision()
        if vs is None:
            return jsonify({'error': '사진 모델을 불러오지 못했어요: ' + str(STATE['vision_error'])}), 500
        from chatbot.vision import analyze_and_explain
        return jsonify(analyze_and_explain(vs, img))


def main():
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default=CONFIG.get('model', 'exaone3.5-2.4b'))
    ap.add_argument('--no-llm', action='store_true')
    ap.add_argument('--no-vision', action='store_true')
    ap.add_argument('--port', type=int, default=8000)
    ap.add_argument('--password', default=None, help='외부 공개 때 접속 비밀번호')
    ARGS = ap.parse_args()
    global PASSWORD
    if ARGS.password:
        PASSWORD = ARGS.password
    print('접속 비밀번호: ' + ('켜짐' if PASSWORD else '없음'), flush=True)
    if not ARGS.no_llm:
        from chatbot.llm import HFChat
        t = time.time(); print(f'LLM 불러오는 중: {ARGS.model}', flush=True)
        STATE['llm'] = HFChat(ARGS.model); STATE['model'] = ARGS.model
        print(f'LLM 준비 ({time.time() - t:.0f}초)', flush=True)
    S.all_names()
    print(f'챗봇: http://localhost:{ARGS.port}   지도: http://localhost:{ARGS.port}/map/', flush=True)
    app.run(host='127.0.0.1', port=ARGS.port, threaded=True)


ARGS = None
if __name__ == '__main__':
    main()
