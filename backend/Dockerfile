# 배구 스파이크 코치 - Cloud Run 등 컨테이너 배포용
FROM python:3.13-slim

# MediaPipe(자세 인식)에 필요한 그래픽 라이브러리
RUN apt-get update \
 && apt-get install -y --no-install-recommends libegl1 libgles2 libglib2.0-0 libgl1 libsm6 libxext6 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY volleycoach ./volleycoach
# 자세 인식 모델을 이미지에 미리 넣어 첫 실행을 빠르게
RUN python -c "from volleycoach.pose import ensure_model; from volleycoach.wide import ensure_detector; ensure_model(); ensure_model(variant='heavy'); ensure_detector()"

ENV PYTHONUNBUFFERED=1 \
    VOLLEYCOACH_DATA_DIR=/tmp/volleycoach \
    PORT=8080
EXPOSE 8080
CMD ["python", "-m", "volleycoach.server"]
