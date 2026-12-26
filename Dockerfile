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
# The connected GitHub writer has a 393 KiB single-blob limit. Keep the
# production source tree intact and apply the reviewed Veo delta in-image.
RUN patch --batch --forward -p1 < /app/ops/main_restore_direct_welcome.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_veo.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_veo_start_guard.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_veo_recovery.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_start_welcome.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_neyronix.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_neyronix_menu_url.patch
RUN patch --batch --forward -p1 < /app/ops/main_neyronix_welcome_card.patch || true
RUN python /app/ops/apply_neyronix_welcome_flow.py
RUN patch --batch --forward -p1 < /app/ops/main_cryptobot_secret.patch || true
RUN patch --batch --forward -p1 < /app/ops/secret_loader_short_deck.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_kling_v3_contract.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_kling_prefer_comet_key.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_kling_text2video_compat.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_disable_kling_i2v.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_limit_runway_diag_output.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_disable_kling_i2v_fallback.patch || true
RUN patch --batch --forward -p1 < /app/ops/main_kling_billing_failures.patch
RUN patch --batch --forward -p1 < /app/ops/main_promo_attempts_v1.patch
RUN patch --batch --forward -p1 < /app/ops/main_kling_no_duplicate.patch
RUN patch --batch --forward -p1 < /app/ops/main_kling_aspect_delivery.patch
RUN patch --batch --forward -p1 < /app/ops/main_kling_delivery_claim.patch
RUN patch --batch --forward -p1 < /app/ops/main_kling_finance_recovery.patch
RUN patch --batch --forward -p1 < /app/ops/main_kling_background.patch
RUN patch --batch --forward -p1 < /app/ops/main_continuation_media.patch
RUN patch --batch --forward -p1 < /app/ops/main_seedance_aspect.patch
RUN patch --batch --forward -p1 < /app/ops/main_seedance_option_ack.patch
RUN patch --batch --forward -p1 < /app/ops/main_seedance_model.patch
RUN patch --batch --forward -p1 < /app/ops/main_kling_options_idempotent.patch
RUN patch --batch --forward -p1 < /app/ops/main_lipsync_route_priority.patch
RUN patch --batch --forward -p1 < /app/ops/main_music_video_segment_duration.patch
RUN patch --batch --forward -p1 < /app/ops/main_lipsync_video_provider.patch
RUN patch --batch --forward -p1 < /app/ops/main_lipsync_duration.patch
RUN patch --batch --forward -p1 < /app/ops/main_owner_translation_test.patch
RUN patch --batch --forward -p1 < /app/ops/main_translation_test_allowlist.patch
RUN patch --batch --forward -p1 < /app/ops/main_translation_test_file_access.patch
RUN patch --batch --forward -p1 < /app/ops/main_translation_language_fix.patch
RUN patch --batch --forward -p1 < /app/ops/main_translation_reservation_guard.patch
RUN patch --batch --forward -p1 < /app/ops/main_translation_delivery_receipt.patch
RUN patch --batch --forward -p1 < /app/ops/main_wallet_reservation_guard.patch
RUN patch --batch --forward -p1 < /app/ops/main_translation_public_flow.patch
RUN python /app/ops/apply_voice_quality_command.py
RUN python /app/ops/apply_web_entitlements.py
RUN sha256sum /app/main.py /app/secret_loader.py
RUN pip install --no-cache-dir -r requirements.txt
# Vocal stem for lip-sync (neyrobot_prod/vocal_separation_local.py): open UVR MDX-Net model, checksum-pinned.
RUN python -c "import hashlib,os,urllib.request; os.makedirs('/app/models',exist_ok=True); p='/app/models/UVR_MDXNET_1_9703.onnx'; urllib.request.urlretrieve('https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/UVR_MDXNET_1_9703.onnx', p); h=hashlib.sha256(open(p,'rb').read()).hexdigest(); assert h=='229ad3bb96a037e89d8ed86732d6d3675856e6a07c3e3f02896eac01ec7ee4be', h"
# Face size of sung shots (neyrobot_prod/shot_qc.face_share): OpenCV YuNet sees turned faces Haar misses.
RUN python -c "import hashlib,urllib.request; p='/app/models/face_detection_yunet_2023mar.onnx'; urllib.request.urlretrieve('https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx', p); h=hashlib.sha256(open(p,'rb').read()).hexdigest(); assert h=='8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4', h"
RUN chmod +x /app/ops/start_telegram_local.sh
ENTRYPOINT ["/usr/bin/tini","--"]
CMD ["/app/ops/start_telegram_local.sh"]
