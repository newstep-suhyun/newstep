# 인터넷 주소로 서비스하기 (Google Cloud Run)

한 번 배포하면 `https://spike-coach-xxxx.a.run.app` 같은 주소가 생기고,
선수·코치는 PC나 안드로이드 브라우저에서 그 주소에 접속해 **접속 코드**만 넣으면 바로 씁니다.
PC를 켜 둘 필요가 없습니다.

## 비용
- 쓰는 동안만 서버가 켜지고, 아무도 안 쓰면 꺼집니다(최소 0대).
- Google Cloud 무료 사용량이 매달 있어서, 팀 단위로 가끔 쓰는 정도면 **0원이거나 아주 적습니다**.
- 카드 등록은 필요합니다. 아래 3단계에서 **예산 알림**을 꼭 걸어 두세요.

## 1. Google Cloud 준비 (처음 한 번)
1. https://console.cloud.google.com 에 Google 계정으로 로그인
2. 위쪽 프로젝트 선택 → **새 프로젝트** → 이름 `spike-coach` → 만들기
3. 왼쪽 메뉴 **결제** → 결제 계정 연결(카드 등록)

## 2. 배포 (Cloud Shell에서 명령 붙여넣기)
콘솔 오른쪽 위 **`>_` (Cloud Shell 활성화)** 버튼을 누르면 브라우저 안에 터미널이 열립니다.
아래 명령을 차례대로 붙여넣으세요. (`원하는코드`는 선수들에게 알려 줄 접속 코드로 바꾸세요)

```bash
git clone -b claude/spike-analyzer https://github.com/newstep-suhyun/newstep.git
```

```bash
cd newstep/backend
```

```bash
gcloud run deploy spike-coach --source . --region asia-northeast3 --memory 2Gi --cpu 2 --max-instances 1 --min-instances 0 --no-cpu-throttling --timeout 900 --allow-unauthenticated --set-env-vars VOLLEYCOACH_ACCESS_CODE=원하는코드
```

- 처음에는 "API를 사용 설정할까요?", "저장소(Artifact Registry)를 만들까요?" 같은 질문이 나옵니다 → 모두 `Y`
- 5~10분 뒤 `Service URL: https://spike-coach-....run.app` 이 나오면 끝. 이 주소를 선수들에게 공유하세요.
- 저장소가 비공개라서 `git clone`이 GitHub 아이디/비밀번호를 물으면, 비밀번호 자리에는
  GitHub **Personal access token**(Settings → Developer settings → Tokens)을 넣습니다.

### 옵션 설명
| 옵션 | 이유 |
|---|---|
| `--region asia-northeast3` | 서울 지역(빠름) |
| `--memory 2Gi --cpu 2` | 자세 인식(MediaPipe)에 필요한 사양 |
| `--max-instances 1` | 분석 작업 상태를 서버 한 대에 저장하므로 **반드시 1** |
| `--min-instances 0` | 안 쓸 때는 꺼져서 비용 0 |
| `--no-cpu-throttling` | 업로드가 끝난 뒤에도 분석을 계속 돌리기 위해 |
| `--allow-unauthenticated` | 누구나 주소로 들어올 수 있게(대신 앱의 접속 코드로 막음) |

## 3. 예산 알림 (꼭!)
콘솔 메뉴 **결제 → 예산 및 알림 → 예산 만들기** → 금액 예: 5,000원 → 50%·90%·100%에서 메일 알림.

## 운영
- **접속 코드 바꾸기** (기존 기기들은 새 코드를 다시 입력해야 함):
  ```bash
  gcloud run services update spike-coach --region asia-northeast3 --update-env-vars VOLLEYCOACH_ACCESS_CODE=새코드
  ```
- **새 버전 반영**: Cloud Shell에서
  ```bash
  cd ~/newstep && git pull && cd backend
  ```
  후 2단계의 `gcloud run deploy ...` 명령을 다시 실행
- **결과 보관**: 서버가 꺼지면(약 15분 미사용) 분석 결과도 사라집니다. 결과 화면은 그때그때 확인하거나
  화면 캡처로 보관하세요. (나중에 Cloud Storage 저장을 붙일 수 있습니다)
- **첫 접속이 느림**: 꺼져 있던 서버가 켜지는 데 10~20초 걸릴 수 있습니다.
- **잠시 막기**: 콘솔 Cloud Run → spike-coach → 삭제하거나, 접속 코드를 바꾸면 됩니다.
- **Claude AI 코치(유료)로 업그레이드할 때**: `--update-env-vars VOLLEYCOACH_COACH=claude` 와 함께
  `ANTHROPIC_API_KEY`를 Secret Manager로 연결합니다(그때 안내 예정). 키를 명령어나 채팅에 직접 붙여넣지 마세요.

## 기술 메모
- 영상은 8MB 조각으로 나눠 올립니다(Cloud Run 요청 한도 32MB 회피, 끊기면 이어 올림).
- 접속 코드는 서버에 환경 변수로만 있고, 브라우저에는 코드에서 만든 서명 쿠키(30일, HttpOnly)만 저장됩니다.
  잘못된 코드는 IP당 1분에 10번까지만 시도할 수 있습니다.
- 컨테이너: `backend/Dockerfile` (Python 3.13, MediaPipe 모델을 이미지에 포함)
