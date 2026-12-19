FROM python:3.13-slim-bookworm
WORKDIR /app
COPY requirements.txt .
# ffprobe inspects video dimensions and container tracks before playback.
RUN pip install --no-cache-dir -r requirements.txt && playwright install-deps chromium && apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/* && useradd -m -u 1000 kmay && mkdir /data && chown kmay /data
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
RUN PLAYWRIGHT_BROWSERS_PATH=/opt/browsers playwright install chromium && chmod -R a+rX /opt/browsers
ENV KMAY_WHISPER_MODEL=/opt/whisper-base HF_HUB_OFFLINE=1 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
COPY speech_model.py ./
RUN python speech_model.py
COPY *.py ./
USER kmay
ENV KMAY_DATA=/data
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8788", "--no-access-log", "--no-proxy-headers", "--timeout-keep-alive", "30"]
