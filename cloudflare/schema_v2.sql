-- 피슐랭 D1 2단계(2026-12-01): 의견·오류 제보, 이용자 리뷰. 여러 번 실행해도 됨.
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('opinion', 'bug')),
  user_id INTEGER, message TEXT NOT NULL, store_key TEXT, store_name TEXT, context TEXT,
  status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'checking', 'done')), memo TEXT);
CREATE INDEX IF NOT EXISTS feedback_ts ON feedback(ts);
CREATE TABLE IF NOT EXISTS user_reviews (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, store_key TEXT NOT NULL, store_name TEXT, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5), body TEXT NOT NULL, menu TEXT,
  status TEXT NOT NULL DEFAULT 'visible' CHECK (status IN ('visible', 'hidden')));
CREATE INDEX IF NOT EXISTS user_reviews_store ON user_reviews(store_key, status);
