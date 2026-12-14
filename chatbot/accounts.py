"""회원·찜·질문 기록 저장소(data/app.sqlite3). 비밀번호는 해시로만 저장한다(werkzeug).
- 역할: user(일반) / dev(개발자). 처음 가입한 계정이 dev 가 된다(그 뒤로는 개발자 화면에서 바꾼다).
- 질문 기록에는 질문·조건·응답 경로·시간만 남기고 IP 등은 남기지 않는다."""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
import threading
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

import os
DB = Path(os.environ.get('LEMONG_APPDB') or Path(__file__).resolve().parent.parent / 'data' / 'app.sqlite3')   # 시험할 때는 다른 파일로
_LOCK = threading.Lock()
USERNAME_RE = re.compile(r'^[A-Za-z0-9가-힣_.-]{3,20}$')

DDL = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, pw_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'dev')), created_at TEXT NOT NULL, last_login TEXT);
CREATE TABLE IF NOT EXISTS bookmarks (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, store_key TEXT NOT NULL, name TEXT, address TEXT,
  lat REAL, lng REAL, score REAL, created_at TEXT NOT NULL, PRIMARY KEY (user_id, store_key));
CREATE TABLE IF NOT EXISTS query_log (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, user_id INTEGER, kind TEXT NOT NULL, question TEXT, cond TEXT,
  path TEXT, seconds REAL, n_results INTEGER, problems TEXT);
CREATE INDEX IF NOT EXISTS query_log_ts ON query_log(ts);
"""


def now() -> str:
    return dt.datetime.now().isoformat(timespec='seconds')


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys = ON')
    return con


def init():
    with _LOCK, connect() as con:
        con.executescript(DDL)


# ---------- 회원 ----------
def register(username: str, password: str) -> tuple[dict | None, str]:
    username = (username or '').strip()
    if not USERNAME_RE.match(username):
        return None, '아이디는 3~20자의 한글·영문·숫자(_ . - 포함)로 정해 주세요.'
    if len(password or '') < 8:
        return None, '비밀번호는 8자 이상으로 정해 주세요.'
    with _LOCK, connect() as con:
        if con.execute('SELECT 1 FROM users WHERE username = ?', (username,)).fetchone():
            return None, '이미 쓰고 있는 아이디예요.'
        first = con.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0
        cur = con.execute('INSERT INTO users (username, pw_hash, role, created_at) VALUES (?, ?, ?, ?)',
                          (username, generate_password_hash(password), 'dev' if first else 'user', now()))
        return {'id': cur.lastrowid, 'username': username, 'role': 'dev' if first else 'user'}, ''


def login(username: str, password: str) -> dict | None:
    with _LOCK, connect() as con:
        r = con.execute('SELECT * FROM users WHERE username = ?', ((username or '').strip(),)).fetchone()
        if not r or not check_password_hash(r['pw_hash'], password or ''):
            return None
        con.execute('UPDATE users SET last_login = ? WHERE id = ?', (now(), r['id']))
        return {'id': r['id'], 'username': r['username'], 'role': r['role']}


def get_user(uid: int | None) -> dict | None:
    if not uid:
        return None
    with connect() as con:
        r = con.execute('SELECT id, username, role FROM users WHERE id = ?', (uid,)).fetchone()
        return dict(r) if r else None


def list_users() -> list[dict]:
    with connect() as con:
        return [dict(r) for r in con.execute(
            """SELECT u.id, u.username, u.role, u.created_at, u.last_login,
                      (SELECT COUNT(*) FROM bookmarks b WHERE b.user_id = u.id) AS n_bookmarks,
                      (SELECT COUNT(*) FROM query_log q WHERE q.user_id = u.id) AS n_queries
               FROM users u ORDER BY u.id""")]


def set_role(uid: int, role: str) -> str:
    if role not in ('user', 'dev'):
        return '알 수 없는 역할'
    with _LOCK, connect() as con:
        if role == 'user' and con.execute("SELECT COUNT(*) FROM users WHERE role = 'dev' AND id != ?", (uid,)).fetchone()[0] == 0:
            return '개발자가 한 명은 있어야 해요.'
        con.execute('UPDATE users SET role = ? WHERE id = ?', (role, uid))
    return ''


# ---------- 찜 ----------
def bookmarks(uid: int) -> list[dict]:
    with connect() as con:
        return [dict(r) for r in con.execute('SELECT * FROM bookmarks WHERE user_id = ? ORDER BY created_at DESC', (uid,))]


def add_bookmark(uid: int, c: dict):
    with _LOCK, connect() as con:
        con.execute("""INSERT OR REPLACE INTO bookmarks (user_id, store_key, name, address, lat, lng, score, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (uid, str(c.get('store_key'))[:200], str(c.get('name') or '')[:100], str(c.get('address') or '')[:200],
                     c.get('lat'), c.get('lng'), c.get('score'), now()))


def remove_bookmark(uid: int, store_key: str):
    with _LOCK, connect() as con:
        con.execute('DELETE FROM bookmarks WHERE user_id = ? AND store_key = ?', (uid, store_key))


# ---------- 질문 기록·통계 ----------
def log_query(uid, kind, question, r: dict):
    try:
        with _LOCK, connect() as con:
            con.execute('INSERT INTO query_log (ts, user_id, kind, question, cond, path, seconds, n_results, problems) VALUES (?,?,?,?,?,?,?,?,?)',
                        (now(), uid, kind, (question or '')[:500], json.dumps(r.get('cond'), ensure_ascii=False), r.get('path'), r.get('seconds'),
                         len((r.get('tool') or {}).get('results') or []), json.dumps(r.get('problems') or [], ensure_ascii=False)))
    except Exception:
        pass                       # 기록 실패가 답변을 막지 않게


def recent_queries(limit: int = 100) -> list[dict]:
    with connect() as con:
        return [dict(r) for r in con.execute(
            """SELECT q.*, u.username FROM query_log q LEFT JOIN users u ON u.id = q.user_id ORDER BY q.id DESC LIMIT ?""", (limit,))]


def stats() -> dict:
    with connect() as con:
        one = lambda q, *a: con.execute(q, a).fetchone()[0]
        today = dt.date.today().isoformat()
        n = one('SELECT COUNT(*) FROM query_log')
        paths = {r[0] or '-': r[1] for r in con.execute('SELECT path, COUNT(*) FROM query_log GROUP BY path')}
        daily = [dict(r) for r in con.execute(
            "SELECT substr(ts, 1, 10) AS day, COUNT(*) AS n, ROUND(AVG(seconds), 2) AS sec FROM query_log GROUP BY day ORDER BY day DESC LIMIT 14")]
        top = [dict(r) for r in con.execute(
            "SELECT question, COUNT(*) AS n FROM query_log WHERE kind = 'chat' GROUP BY question ORDER BY n DESC LIMIT 10")]
        return {'queries': n, 'today': one('SELECT COUNT(*) FROM query_log WHERE ts >= ?', today),
                'avg_seconds': one('SELECT ROUND(AVG(seconds), 2) FROM query_log'),
                'no_result': one('SELECT COUNT(*) FROM query_log WHERE n_results = 0'),
                'guard_fail': one("SELECT COUNT(*) FROM query_log WHERE problems IS NOT NULL AND problems != '[]'"),
                'paths': paths, 'daily': daily, 'top_questions': top,
                'users': one('SELECT COUNT(*) FROM users'), 'bookmarks': one('SELECT COUNT(*) FROM bookmarks')}
