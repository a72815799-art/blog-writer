# verify/ — blog-writer-1 검증용 프로그램 (검증팀)

개발팀과 분리된 검증팀이 만든 프로그램입니다. 제품 코드는 고치지 않고, 임시 폴더에서 가짜 부품으로 제품을 돌려 봅니다.

## 돌리는 법

verify 작업트리(`C:\projects\blog-writer-verify`) 맨 위 폴더에서:

```
git fetch origin && git merge --no-edit origin/main
C:\projects\blog-writer\venv\Scripts\python.exe verify\run_all.py
```

1~2분 걸립니다. 화면에 K1~K21 표가 나오고, `docs/verify/결과_<날짜>.md`에 자세한 표가 저장됩니다.

## 부르지 않는 것 (돈·바깥 호출 0)

- Claude API: `writer._client`를 가짜 작성기로 바꿈. 진짜 `anthropic.Anthropic`이 불리면 덫에 걸려 실패로 표시.
- 네이버·크롬: `publisher.sync_playwright`를 가짜 네이버로 바꿈. 진짜 playwright, 소켓 연결, `requests`도 덫.
- git push·pull: 가짜. add·commit은 임시 폴더 안의 가짜 claude-settings 저장소에서만 진짜로 돌림(무엇이 커밋됐는지 보려고).
- `.env`는 읽지 않음(`dotenv.load_dotenv`를 막고 불러옴). 실제 `data/`, 실제 claude-settings, `data/browser_profile`은 건드리지 않음.
- 예외: `secret_scan.py`는 실제 claude-settings의 `이음랩/블로그/`를 **읽기만** 해서 키 모양 글자를 찾음(값은 화면에 안 냄).

## 파일

| 파일 | 하는 일 |
|---|---|
| `sandbox.py` | 임시 폴더에 가짜 claude-settings(글감·승인·초안·발행기록·총괄.md)와 가짜 data/를 만들고 바꿔 끼우는 자리(`IEUM_SETTINGS_DIR`, `ieum_bridge.GIT_RUNNER`, `publisher.sync_playwright`)를 가짜로 바꿈. 시계는 2026-01-05 10:00부터 1분씩 |
| `fakes.py` | 가짜 작성기(6,000자 넘는 글·표·굵게·목록·링크·이모지), 가짜 네이버(브라우저 연 횟수·임시저장·발행·발행확인 클릭 수), 가짜 git(push 실패 n회, pull 실패) |
| `scenes.py` | 기능 재현 S1·S2·S3·S9·S10·S11·S13, 총괄 메모(K11)·발행기록(K12)·기본 임시저장(K5), 관찰 O1·O2 |
| `bombard.py` | 우회 경로 폭격 B1~B14 + S16·S18·같은 분 승인 + 코드 읽기(K3: 네이버로 가는 호출 위치 목록) |
| `score_draft.py` | 초안 md 채점(팀지시문 3장 8항목, 본문 손실 0자) |
| `secret_scan.py` | 저장소 전체 이력·추적 파일·`이음랩/블로그/`의 키 모양 검사(파일 이름만) |
| `v16_check.py` | (blog-writer-2) 가짜 크롬으로 네이버 연결 테스트·로그인 대기·잠금·캡처·옛 쿠키·업데이터 빠짐·버전·승인 우회(V3~V11). 재검증(1205)에 V8b(옛 쿠키 집중 재현 6경우)·OBS(실패 안내 색·사진 문장·비활성 버튼·업데이트 문구) 추가. `python verify16_check.py` → `docs/verify/결과_v16_<날짜>.md` |
| `run_all.py` | 위를 모두 돌리고 제품 테스트(pytest)까지 실행, K1~K21 표 |

## 결과 읽는 법

- ✅ 합격 / ❌ 불합격 / 아직 = 개발팀 실제 점검 1회, 브라우저 캡처, 성화 확인이 있어야 판정 가능.
- B5 `⚠ 엄격 해석만`: `상태 : 승인`처럼 띄어쓰기만 다른 승인 파일이 통과함. 검증계획 6장 3번(엄격 해석)은 성화 승인 대기라 K1 판정에는 넣지 않고 따로 표시.
- 관찰 O1·O2: 합격 기준에 직접 없는 엉뚱한 사용. 개발팀 참고용.

## blog-writer-2 추가 (2026-12-05)

- `fakes.py`의 가짜 네이버가 로그인 쿠키(NID_AUT, 가짜 값)를 돌려줌 — v1.6부터 제품이 쿠키를 먼저 보기 때문(없으면 로그인 대기에 걸려 K1·K5~K7이 거짓 ❌).
- `bombard.py` K3 코드 읽기: `diagnose()`(연결 테스트, 글 안 씀)를 허용 목록에 넣고, `_open_editor`도 guard 뒤인지 봄.
- `screens.py serve_settings` + `capture_settings`: 설정 화면 네이버 칸(진행 중·완료·옛 쿠키) PC·휴대폰 폭 캡처 `docs/verify/캡처/B2_*.png`.
