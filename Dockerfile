FROM node:22-bookworm-slim AS js
FROM python:3.12-slim-trixie

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-liberation ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 streamcuts \
    && mkdir -p /data && chown streamcuts:streamcuts /data
COPY --from=js /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY backend/requirements-stream.txt backend/requirements-stream.txt
RUN pip install --no-cache-dir -r backend/requirements-stream.txt
COPY VERSION streamcuts.py LICENSE LICENSE-FrameForge ./
COPY backend/sharkyclips backend/sharkyclips
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 SHARKYCLIPS_HOME=/data HF_HOME=/data/huggingface
USER streamcuts
VOLUME ["/data"]
EXPOSE 8766
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8766/api/auth/status', timeout=3).close()"
ENTRYPOINT ["python", "streamcuts.py"]
CMD ["--lan"]
