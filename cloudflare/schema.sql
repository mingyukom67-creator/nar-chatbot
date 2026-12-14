-- 피슐랭 D1 데이터베이스(회원·찜·질문 기록). 비밀번호는 해시(PBKDF2)만 저장.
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
