# 배구 스파이크 코치 - Cloud Run 등 컨테이너 배포용
FROM python:3.13-slim

# MediaPipe(자세 인식)에 필요한 그래픽 라이브러리, 경기 랠리 모음 영상(ffmpeg)과 점수판 한글 글꼴
RUN apt-get update \
 && apt-get install -y --no-install-recommends libegl1 libgles2 libglib2.0-0 libgl1 libsm6 libxext6 \
    ffmpeg fonts-nanum \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# 등번호 읽기(글자 인식). opencv-python(GUI판)을 끌어오지 않게 의존성은 따로 설치
RUN pip install --no-cache-dir onnxruntime pyclipper shapely six PyYAML Pillow \
 && pip install --no-cache-dir --no-deps rapidocr-onnxruntime==1.2.3

COPY volleycoach ./volleycoach
# 자세 인식 모델을 이미지에 미리 넣어 첫 실행을 빠르게
RUN python -c "from volleycoach.pose import ensure_model; from volleycoach.wide import ensure_detector; ensure_model(); ensure_model(variant='heavy'); ensure_detector(); from volleycoach.jersey import _recognizer; assert _recognizer()"

# 겹친 선수 팔다리 바로잡기용 여러 사람 자세 모델(RTMO). 못 받아도 빌드는 계속(그 기능만 꺼짐)
RUN python -c "from volleycoach.limbs import ensure_rtmo; print('RTMO 모델:', ensure_rtmo())"

ENV PYTHONUNBUFFERED=1 \
    VOLLEYCOACH_DATA_DIR=/tmp/volleycoach \
    PORT=8080
EXPOSE 8080
CMD ["python", "-m", "volleycoach.server"]
