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
- `storage.objects.get access` / `Permission ... denied` 오류로 실패하면(새 프로젝트에서 흔함) 빌드 권한을 주고
  1분 뒤 배포 명령을 다시 실행하세요:
  ```bash
  PROJECT=$(gcloud config get-value project); PN=$(gcloud projects describe $PROJECT --format='value(projectNumber)')
  ```
  ```bash
  gcloud projects add-iam-policy-binding $PROJECT --member=serviceAccount:$PN-compute@developer.gserviceaccount.com --role=roles/run.builder
  ```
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

## 4. 분석 결과 보관
서버는 약 15분 동안 안 쓰면 꺼지고, 그때 서버 안의 임시 결과도 지워집니다. 그래서 결과를 세 겹으로 남깁니다.

| 방법 | 설정 | 다시 보는 법 |
|---|---|---|
| **이 기기에 자동 저장** | 필요 없음 | 같은 폰/PC의 '최근 분석'에서 바로 열림(최근 30개, 서버가 꺼져도·인터넷이 없어도 열림) |
| **파일로 저장** | 필요 없음 | 결과 화면 아래 **⬇ 파일로 저장** → 사진까지 든 HTML 파일 1개. 카톡·메일로 코치에게 보내거나 다른 기기에서 열기 |
| **서버에 영구 보관** (선택) | 아래 명령 한 번 | 결과 주소(`…/#/job/…`)만 있으면 어느 기기에서나 열림 |

> 브라우저의 "인터넷 사용 기록/사이트 데이터 삭제"를 하면 기기 저장분은 지워집니다. 중요한 결과는 파일로도 저장하세요.

### 서버에 영구 보관 켜기 (Cloud Storage, 선택)
결과 1개가 약 0.5MB라 1,000개를 보관해도 한 달 수십 원 수준입니다. Cloud Shell에서 차례로:

```bash
PROJECT=$(gcloud config get-value project); BUCKET=$PROJECT-spike-results
```

```bash
gcloud storage buckets create gs://$BUCKET --location asia-northeast3 --uniform-bucket-level-access
```

```bash
gcloud storage buckets add-iam-policy-binding gs://$BUCKET --member=serviceAccount:$(gcloud projects describe $PROJECT --format='value(projectNumber)')-compute@developer.gserviceaccount.com --role=roles/storage.objectUser
```

```bash
gcloud run services update spike-coach --region asia-northeast3 --execution-environment gen2 --add-volume name=results,type=cloud-storage,bucket=$BUCKET --add-volume-mount volume=results,mount-path=/results --update-env-vars VOLLEYCOACH_ARCHIVE_DIR=/results
```

- 이후 분석이 끝날 때마다 결과 사진과 내용이 버킷에 복사됩니다(원본 영상은 저장하지 않음).
- 보관된 결과는 콘솔 **Cloud Storage → 버킷**에서 볼 수 있고, 지우려면 거기서 폴더를 삭제합니다.
- 한 번 설정하면 나중에 `gcloud run deploy`로 새 버전을 올려도 유지됩니다.

### 경기 영상 한도만 간단히 늘리기 (3GB 이하, 선택)
서버 메모리를 늘리고 한도를 올리는 한 줄 방법입니다. 700MB보다 큰 원본은 서버가 먼저 1280px로 줄여서 분석합니다.
3GB가 넘는 영상이나 더 안정적인 방법은 아래 '바로 올리기'를 쓰세요.

```bash
gcloud run services update spike-coach --region asia-northeast3 --memory 4Gi --update-env-vars VOLLEYCOACH_MATCH_MAX_MB=2500
```

### 큰 경기 영상 바로 올리기 켜기 (위 보관 버킷이 있어야 함, 선택)
휴대폰에서 영상을 줄이지 못할 때(4K 원본, 영상 줄이기를 지원하지 않는 브라우저 등) 원본을 서버 대신
**Cloud Storage로 바로** 올리고, 서버가 줄여서 분석합니다. 한도는 기본 20GB이고, 끊겨도 이어서 올라갑니다.
원본은 서버가 줄인 직후 지우며, 혹시 남은 원본도 하루 뒤 자동으로 지워집니다. Cloud Shell에서 차례로:

```bash
PROJECT=$(gcloud config get-value project); BUCKET=$PROJECT-spike-results; SITE=https://newstep11.web.app
```

```bash
printf '[{"origin":["%s"],"method":["PUT","OPTIONS"],"responseHeader":["Content-Type","Content-Range","Range"],"maxAgeSeconds":3600}]' "$SITE" > cors.json && gcloud storage buckets update gs://$BUCKET --cors-file=cors.json
```

```bash
printf '{"rule":[{"action":{"type":"Delete"},"condition":{"age":1,"matchesPrefix":["uploads/"]}}]}' > life.json && gcloud storage buckets update gs://$BUCKET --lifecycle-file=life.json
```

```bash
gcloud run services update spike-coach --region asia-northeast3 --memory 4Gi --update-env-vars VOLLEYCOACH_UPLOAD_BUCKET=$BUCKET
```

- `SITE`는 접속하는 사이트 주소로 바꿔 주세요(run.app 주소로도 쓰면 쉼표로 함께: `"https://a.web.app","https://b.run.app"` 형식은 cors.json을 직접 고치면 됩니다).
- 메모리 4Gi: 큰 원본을 줄인 영상과 모음 영상을 서버 메모리에 잠시 두기 때문입니다.
- 원본이 4K·60fps면 서버에서 줄이는 데 영상 길이의 절반~한 배 정도 걸립니다(25분 영상 → 15~25분).

## 5. 쉬운 주소 만들기 (Firebase Hosting, 무료)
`https://spike-coach-66647738189.asia-northeast3.run.app` 대신 **`https://원하는이름.web.app`** 으로 접속하게 합니다.
Firebase Hosting이 받은 요청을 그대로 Cloud Run 서버로 넘겨 줍니다. 기존 run.app 주소도 계속 됩니다.

1. https://console.firebase.google.com 접속 → **프로젝트 추가(Firebase 시작하기)** →
   이름 입력란 아래 **"Google Cloud 프로젝트에 Firebase 추가"** 에서 기존 프로젝트(volley-check) 선택 → 계속
   (Google 애널리틱스는 꺼도 됩니다)
2. Cloud Shell에서 최신 코드를 받고 서버를 다시 배포 (Firebase용 변경 포함):
   ```bash
   cd ~/newstep && git pull && cd backend
   ```
   그다음 2단계의 `gcloud run deploy ...` 명령을 다시 실행
3. Firebase 로그인 (화면의 주소를 열어 Google 계정으로 승인 → 받은 코드를 붙여넣기):
   ```bash
   cd ~/newstep/firebase && firebase login --no-localhost
   ```
4. 원하는 이름으로 사이트 만들기 (영문 소문자·숫자·하이픈, 다른 사람이 쓰는 이름이면 다른 이름으로):
   ```bash
   PROJECT=$(gcloud config get-value project); SITE=volley-coach
   ```
   ```bash
   firebase hosting:sites:create $SITE --project $PROJECT
   ```
   ```bash
   firebase target:apply hosting coach $SITE --project $PROJECT && firebase deploy --only hosting --project $PROJECT
   ```
5. `Hosting URL: https://volley-coach.web.app` 이 나오면 끝. 이 주소를 공유하세요.

- 쿠키 이름이 바뀌어서 이미 접속했던 기기는 접속 코드를 한 번 다시 입력해야 합니다.
- 앞으로 서버 새 버전은 2단계 `gcloud run deploy`만 하면 되고, Firebase는 다시 할 필요가 없습니다.
- `firebase: command not found` 가 나오면 `npm install -g firebase-tools` 후 다시 하세요.

## 6. 자동 배포 (한 번 설정하면 끝)
GitHub의 `claude/spike-analyzer` 브랜치에 새 코드가 올라오면 Cloud Build가 저장소의 `cloudbuild.yaml`대로
서버를 새로 만들어 배포합니다. 이후로는 `gcloud run deploy`를 직접 할 필요가 없습니다.
접속 코드·메모리·결과 보관 같은 설정은 그대로 유지됩니다.

1. Cloud Shell에서 배포 권한 주기 (차례로):
   ```bash
   PROJECT=$(gcloud config get-value project); PN=$(gcloud projects describe $PROJECT --format='value(projectNumber)'); SA=$PN-compute@developer.gserviceaccount.com
   ```
   ```bash
   gcloud projects add-iam-policy-binding $PROJECT --member=serviceAccount:$SA --role=roles/run.developer
   ```
   ```bash
   gcloud projects add-iam-policy-binding $PROJECT --member=serviceAccount:$SA --role=roles/iam.serviceAccountUser
   ```
2. 콘솔 검색창에 **Cloud Build** → 왼쪽 **트리거** → 위쪽 **트리거 만들기**
   - 이름: `auto-deploy`, 리전: `global`
   - 이벤트: **브랜치로 푸시**
   - 소스: **1세대** → 저장소: **새 저장소 연결** → **GitHub (Cloud Build GitHub 앱)** → 로그인·승인 →
     `newstep-suhyun/newstep` 선택 → 연결
   - 브랜치: `^claude/spike-analyzer$`
   - 구성: **Cloud Build 구성 파일(yaml 또는 json)**, 위치: `/cloudbuild.yaml`
   - 서비스 계정: `…-compute@developer.gserviceaccount.com` 선택 → **만들기**
3. 트리거 목록에서 `auto-deploy` 오른쪽 **실행** → 브랜치 그대로 **트리거 실행**.
   왼쪽 **기록**에서 초록 체크(약 5~10분)가 뜨면 성공.

- 배포가 잘못되면: 콘솔 **Cloud Run → spike-coach → 버전** 탭에서 이전 버전에 트래픽 100%를 주면 바로 되돌아갑니다.
- 비용: Cloud Build는 매달 무료 사용량(빌드 2,500분)이 있어서 이 정도는 0원입니다.

## 운영
- **접속 코드 바꾸기** (기존 기기들은 새 코드를 다시 입력해야 함):
  ```bash
  gcloud run services update spike-coach --region asia-northeast3 --update-env-vars VOLLEYCOACH_ACCESS_CODE=새코드
  ```
- **새 버전 반영**: 6단계 자동 배포를 켰다면 할 일 없음. 안 켰다면 Cloud Shell에서
  ```bash
  cd ~/newstep && git pull && cd backend
  ```
  후 2단계의 `gcloud run deploy ...` 명령을 다시 실행
- **코치 화면**: `https://newstep11.web.app/#/coach` (홈 맨 아래 링크). 코치 코드는 따로 정하지 않으면 접속 코드와 같습니다.
  따로 정하려면
  ```bash
  gcloud run services update spike-coach --region asia-northeast3 --update-env-vars VOLLEYCOACH_ADMIN_CODE=원하는코드
  ```
  코치 코멘트와 사용자 평가는 4단계 결과 보관(Cloud Storage)을 켜야 서버가 다시 시작돼도 남습니다.
- **첫 접속이 느림**: 꺼져 있던 서버가 켜지는 데 10~20초 걸릴 수 있습니다.
- **잠시 막기**: 콘솔 Cloud Run → spike-coach → 삭제하거나, 접속 코드를 바꾸면 됩니다.
- **Claude AI 코치(유료)로 업그레이드할 때**: `--update-env-vars VOLLEYCOACH_COACH=claude` 와 함께
  `ANTHROPIC_API_KEY`를 Secret Manager로 연결합니다(그때 안내 예정). 키를 명령어나 채팅에 직접 붙여넣지 마세요.

## 기술 메모
- 영상은 4MB 조각으로 나눠 올립니다(Cloud Run 요청 한도 32MB 회피, 끊기면 이어 올림).
- 접속 코드는 서버에 환경 변수로만 있고, 브라우저에는 코드에서 만든 서명 쿠키(30일, HttpOnly)만 저장됩니다.
  잘못된 코드는 IP당 1분에 10번까지만 시도할 수 있습니다.
- 컨테이너: `backend/Dockerfile` (Python 3.13, MediaPipe 모델을 이미지에 포함)
