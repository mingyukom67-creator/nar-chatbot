-- 피슐랭 D1 3단계(2026-12-01): 리뷰 검열(자동 걸러내기 사유, 신고). 한 번만 실행(ALTER 는 다시 실행하면 오류).
ALTER TABLE user_reviews ADD COLUMN flag TEXT;            -- 자동 검열·신고 사유(NULL 이면 문제 없음, 'ok' 는 관리자가 승인)
ALTER TABLE user_reviews ADD COLUMN reports INTEGER NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS review_reports (
  review_id INTEGER NOT NULL REFERENCES user_reviews(id) ON DELETE CASCADE, user_id INTEGER NOT NULL,
  ts TEXT NOT NULL, reason TEXT, PRIMARY KEY (review_id, user_id));
