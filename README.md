# newstep — 배구 동작 AI 코치

짧은 배구 연습/경기 영상을 올리면 동작을 분석해
**잘하고 있는 점**, **개선할 점**, **개선 방법**을 텍스트와 이미지로 알려주는 웹앱입니다.
(Windows 브라우저, 안드로이드에서 사용)

## 로드맵
| 단계 | 내용 |
|---|---|
| 0 | 저장소 구조, 개발 환경 |
| 1 | 분석 엔진: 영상 → 관절 인식 → 스파이크 측정 → 표시 이미지 |
| 2 | AI 피드백(Claude): 잘한 점 / 개선점 / 방법 |
| 3 | 웹 화면: 업로드 → 진행 → 결과 |
| 4 | 연습 드릴 + 영상 링크 추천 |
| 5 | 교정 영상(본인 영상 위 안내 표시) |
| 6 | 기술 확장(서브·리시브·토스·블로킹), 기록 추적 |
| 7 | 안드로이드 앱 포장, AI 시범 영상 검토 |

첫 대상 기술: **스파이크** (측면 촬영, 1인, 5~15초)

## 1단계: 스파이크 분석 엔진 (backend/)

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m volleycoach 내_스파이크.mp4 -o out   # 첫 실행 때 자세 인식 모델(약 9MB) 자동 다운로드
pytest
```

결과: `out/report.json`(측정값, 잘한 점, 개선할 점과 방법), `out/*.jpg`(단계별 관절 표시 이미지), `out/summary.jpg`

측정 항목: 도약 전 무릎 굽힘 · 팔 백스윙 · 점프 높이 · 활 당기기(팔꿈치 높이) · 타점 팔꿈치 펴짐 ·
타점 팔 각도 · 타점 타이밍(최고점 대비) · 착지 무릎 굽힘

촬영 팁: 측면에서, 선수 전신(발 포함)이 보이게, 도움닫기부터 착지까지 5~15초.

## 2단계: 코치 피드백

```bash
python -m volleycoach 내_스파이크.mp4 -o out                  # 무료 템플릿 코치 (기본)
python -m volleycoach 내_스파이크.mp4 -o out --coach claude   # AI 코치 (선택, ANTHROPIC_API_KEY 필요)
```

결과 `out/coach.json`: 총평 · 잘한 점 · 개선할 점(최대 3개: 문제/이유/한 줄 큐/드릴/유튜브 검색어) ·
다음 연습 집중 포인트 · 촬영 팁. 두 방식은 같은 형식이라 언제든 바꿔 쓸 수 있습니다.

- **template (기본, 무료)**: 측정 항목별 코칭 문장·드릴 라이브러리(`volleycoach/template_coach.py`)로 작성.
  AI·네트워크·비용 없음. 같은 영상이면 항상 같은 결과. 부상 위험(착지)을 우선 지적.
- **claude (선택, 유료)**: 측정값과 장면 이미지를 Claude에 보내 더 자연스러운 문장 생성.
- 촬영 각도 때문에 불확실한 지적은 두 방식 모두 "참고용"으로 표시합니다.

## 3단계: 웹앱 (Windows 브라우저 · 안드로이드)

### Windows PC에서 실행
1. [Python 3.11 이상](https://www.python.org/downloads/) 설치 (설치 화면에서 "Add python.exe to PATH" 체크)
2. 이 저장소를 내려받고 명령 프롬프트(cmd)에서:
   ```bat
   cd newstep\backend
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   python -m volleycoach.server
   ```
3. 브라우저에서 http://localhost:8000 접속 → 영상 올리기

### 안드로이드 폰에서 쓰기
- PC와 폰을 **같은 Wi-Fi**에 연결하고, 폰 브라우저에서 `http://<PC의 IP 주소>:8000` 접속
  (PC IP는 cmd에서 `ipconfig` → "IPv4 주소"). Windows 방화벽이 물으면 "허용".
- "영상 선택 또는 촬영"을 누르면 갤러리에서 고르거나 바로 촬영할 수 있습니다.

### 구성
- 서버 `volleycoach/server.py` (FastAPI): 업로드 → 백그라운드 분석(한 번에 하나) → 진행률·결과 API
  - `POST /api/uploads` → `PUT /api/uploads/{id}?offset=` (4MB 조각) → `POST /api/uploads/{id}/complete` 조각 업로드(200MB 이하, 이어 올리기)
  - `POST /api/analyze` 작은 영상 한 번에 업로드 · `GET /api/jobs/{id}` 진행/결과 · `GET /api/jobs/{id}/images/{name}` 장면 이미지
  - 원본 영상은 분석 후 1시간 보관(고정밀 재분석용) 뒤 삭제, 결과는 최근 50개만 보관 (`backend/data/`)
  - 15초보다 긴 영상은 앞 15초만, 60fps 영상은 30fps로 솎아서 분석
- 화면 `volleycoach/web/` (HTML/CSS/JS, 빌드 불필요, PWA): 업로드 → 진행 표시 → 결과(총평, 단계별 장면, 잘한 점,
  개선점과 드릴·유튜브 링크, 다음 연습 포인트, 측정값, 촬영 팁), 최근 분석 기록
- AI 코치를 쓰려면 `python -m volleycoach.server --coach claude` (실패하면 자동으로 무료 템플릿 코치 사용)

## 인터넷 주소로 서비스하기 (Cloud Run + 접속 코드)
PC 없이 `https://….run.app` 주소로 누구나 접속하게 하려면 **[docs/deploy-cloud-run.md](docs/deploy-cloud-run.md)** 를 따라 하세요.
- 환경 변수 `VOLLEYCOACH_ACCESS_CODE`를 설정하면 첫 화면에서 접속 코드를 묻습니다(맞으면 30일 유지).
  PC에서 직접 돌릴 때도 `set VOLLEYCOACH_ACCESS_CODE=코드` 후 실행하면 같은 잠금을 쓸 수 있습니다.
- 분석 결과는 브라우저(IndexedDB)에 자동 보관되고, **⬇ 파일로 저장**으로 HTML 한 파일로 내려받을 수 있습니다.
- `VOLLEYCOACH_ARCHIVE_DIR`를 지정하면 결과를 그 폴더(예: Cloud Storage 연결 폴더)에도 복사해 서버가 꺼져도 남습니다.
- 영상에 여러 명이 있으면 **선수 고르기** 화면이 나옵니다. 점프·팔 동작·크기·위치로 고른 **추천** 선수가 미리 표시되고, 다른 선수를 누르면 그 선수를 분석합니다(후보가 1명이어도 확인 화면이 나옵니다). 후보에 없으면 **직접 지정하기**로 장면을 넘겨 선수를 누르면, 그 주변을 확대해 인식하고 옷 색으로 같은 선수를 끝까지 따라갑니다.
- **🎬 슬로우 모션 + 장면별 코멘트**: 결과 화면에서 분석 구간(도움닫기~착지)을 뼈대가 그려진 영상으로 0.25배·0.5배·보통 속도로 봅니다. 도약 준비·도약·타점·착지 장면에서 자동으로 잠깐 멈추고 그 장면의 측정값·코멘트·고칠 점을 보여 주며, 장면 버튼으로 바로 이동할 수 있습니다(영상도 기기에 함께 저장).
- **고정밀 모드**: 선수 고르기 화면에서 체크하거나, 결과 화면의 **🔍 고정밀로 다시 분석**(분석 후 1시간 안)을 누르면 MediaPipe heavy 모델로 선수 주변을 확대해 다시 인식합니다(약 1.7배 시간).
