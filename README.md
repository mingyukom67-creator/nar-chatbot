# 나르챗봇

천안·아산 피자집을 찾아 주는 리뷰 기반 맛집 챗봇입니다. 배달의민족·요기요·네이버 리뷰로 계산한 종합점수와 리뷰 사진 속 토핑 판정으로 가게를 골라 줍니다.

- 서비스 주소: https://pishulaeng.pages.dev (Cloudflare Pages)
- 범위: 천안·아산 가게 325곳(피자 291곳, 배달전문점 98곳), 리뷰 12,903건 기준(2026-12-01)

## 할 수 있는 질문

- 지역·메뉴: "불당동 피자 추천", "두정동 가성비 피자"
- 토핑: "올리브 빼고 양파 많은 피자집", "새우 올라간 피자"
- 양 조건: "치즈 많은 피자", "토핑 푸짐한 피자" (리뷰 글에서 '많다/적다' 언급을 셈)
- 가게 정보: "프레드피자 리뷰 괜찮아?"
- 이어 묻기: "아산에서는?"

## 구조

| 폴더 | 내용 |
|---|---|
| `cloudflare/` | 지금 서비스 중인 판. Pages Functions(`functions/api/[[path]].js`), 검색·규칙 해석기(`_lib/core.js`), AI 질문 해석기(`_lib/parser.js`), 로그인(`_lib/auth.js`), D1 표(`schema*.sql`), 빌드(`build_cf.py`), 해석기 평가(`eval/`) |
| `web/` | 챗봇 화면(`chat.html`), 개발자 화면(`dev.html`), PC판 지도(`map.html`)와 지도 데이터 |
| `app.py`, `chatbot/` | PC에서 돌리는 Flask 판(포트 8000, EXAONE 3.5 2.4B를 transformers로 실행) |
| `cheonan/` | 데이터 만들기 단계별 스크립트(가게 연결, 네이버 리뷰, 사진 토핑 판정, 리뷰 글 보정, 사진 분류기, 리뷰 글 '치즈 많이' 근거) |
| `eval/` | PC판 한국어 소형 LLM 비교 실험(EXAONE, Kanana, Qwen, Bllossom)과 결과 |
| `oracle/`, `package/`, `tools/` | 오라클 클라우드 배포, 다른 PC용 설치 묶음, 모델 내려받기 스크립트 |
| `data/` | 집계 DB `pishulaeng_20261201.sqlite3`(가게별 점수·사진 토핑 수), 토핑·치즈 근거 요약 CSV, 사진 분류기 가중치 |

## 동작 방식

1. **질문 해석**: 규칙 해석기가 지역·토핑·종류·정렬을 읽습니다. 모든 낱말을 규칙이 알아들으면 그대로 쓰고, 아니면 Workers AI(Gemma 4)로 JSON 조건을 뽑은 뒤 규칙으로 보정합니다.
2. **검색**: 뺄 토핑이 피자 사진의 10% 이상 보이는 가게는 빼고, 원하는 토핑은 15% 이상인 가게만 남긴 뒤 `종합점수 + 60×원하는 토핑 비율 − 100×뺄 토핑 비율`로 정렬합니다. 치즈·토핑 양은 리뷰 글 언급 수로 판단합니다.
3. **답변**: 검색 결과만 넘겨 AI가 3~5문장으로 답합니다. 결과에 없는 가게 이름·숫자가 나오면 버리고 정형 답변을 냅니다. AI 하루 무료 사용량(1만 뉴런, 매일 오전 9시 초기화)을 다 쓰면 정형 답변만 나갑니다.

## 실행

**Cloudflare 판**

```powershell
cd cloudflare
python build_cf.py              # data.js 와 public/ 을 만든다(지도 파일은 별도 지도 작업 폴더에서 복사)
npx wrangler pages dev --port 8788
npx wrangler pages deploy --project-name pishulaeng --branch main
```

로그인 서명 키는 `npx wrangler pages secret put SESSION_SECRET` 으로 넣고, 로컬에서는 `cloudflare/.dev.vars` 에 둡니다. 자세한 내용은 `cloudflare/사용안내.md`.

**PC 판**: `챗봇_실행.cmd` 또는 `python app.py` → http://localhost:8000 . 패키지는 `package/requirements.txt`, 모델은 `tools/download_models.py`.

## 올리지 않은 것

- 비밀 값: `.dev.vars`, `data/secret.key`, 회원 DB `data/app.sqlite3`, 지도 키가 든 `web/mapdata_*/config.js`(`config.example.js` 참고)
- 리뷰 원문과 사진 판정 원본 CSV, 사진 특징 파일(`photo_feats.npz`, 42MB): 수집한 리뷰 글이 들어 있어 공개하지 않습니다.
- 설치하면 다시 생기는 것: `_pkgs*`(파이썬 패키지), `node_modules`, `cloudflare/public`, `functions/_lib/data.js`
- LLM·사진 모델 가중치: `tools/download_models.py` 로 내려받습니다.

## 라이선스 참고

PC 판의 EXAONE 3.5는 비상업용 라이선스입니다. 상업적으로 쓰려면 다른 모델로 바꿔야 합니다.
