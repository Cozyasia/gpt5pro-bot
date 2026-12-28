# Docker deployment for local Telegram Bot API. Existing Python runtime remains unchanged until manually switched.
FROM debian:bookworm-slim AS telegram-builder
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends git cmake g++ make gperf libssl-dev zlib1g-dev libcurl4-openssl-dev ca-certificates && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 --recursive https://github.com/tdlib/telegram-bot-api.git /src/telegram-bot-api  && cmake -S /src/telegram-bot-api -B /build -DCMAKE_BUILD_TYPE=Release  && cmake --build /build --target telegram-bot-api -j 2

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends libssl3 libcurl4 ca-certificates ffmpeg tini patch fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
COPY --from=telegram-builder /build/telegram-bot-api /usr/local/bin/telegram-bot-api
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir -r requirements.txt
# Доктор Пульс: свои библиотеки, чтобы версии не пересекались с Neyronix.
RUN python -m venv /opt/doctor && /opt/doctor/bin/pip install --no-cache-dir -r doctor_puls/requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends nginx-light && rm -rf /var/lib/apt/lists/*
# Vocal stem for lip-sync (neyrobot_prod/vocal_separation_local.py): open UVR MDX-Net model, checksum-pinned.
RUN python -c "import hashlib,os,urllib.request; os.makedirs('/app/models',exist_ok=True); p='/app/models/UVR_MDXNET_1_9703.onnx'; urllib.request.urlretrieve('https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/UVR_MDXNET_1_9703.onnx', p); h=hashlib.sha256(open(p,'rb').read()).hexdigest(); assert h=='229ad3bb96a037e89d8ed86732d6d3675856e6a07c3e3f02896eac01ec7ee4be', h"
# Face size of sung shots (neyrobot_prod/shot_qc.face_share): OpenCV YuNet sees turned faces Haar misses.
RUN python -c "import hashlib,urllib.request; p='/app/models/face_detection_yunet_2023mar.onnx'; urllib.request.urlretrieve('https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx', p); h=hashlib.sha256(open(p,'rb').read()).hexdigest(); assert h=='8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4', h"
RUN chmod +x /app/ops/start_telegram_local.sh
ENTRYPOINT ["/usr/bin/tini","--"]
CMD ["/app/ops/start_telegram_local.sh"]
