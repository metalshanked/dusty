FROM node:24-bookworm-slim AS frontend
WORKDIR /ui
COPY package*.json ./
RUN npm ci
COPY tsconfig.json ./
COPY web ./web
RUN npm run check

FROM python:3.13-alpine
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN apk upgrade --no-cache \
    && apk add --no-cache tzdata openssl \
    && pip install --no-cache-dir -r requirements.txt \
    && pip check \
    && python -m pip uninstall --yes pip \
    && addgroup -S dusty && adduser -S -u 10001 -G dusty dusty \
    && mkdir -p /data /run/dusty-tls && chown dusty:dusty /data /run/dusty-tls
COPY *.py ./
COPY dusty ./dusty
COPY static ./static
COPY LICENSE NOTICE VOSK-LICENSE /app/licenses/
COPY tools/prepare_voice.py ./tools/
RUN python tools/prepare_voice.py static/voice/model.tar.gz
COPY --from=frontend /ui/node_modules/three/LICENSE /app/licenses/THREE-LICENSE
COPY --from=frontend /ui/static/dist ./static/dist
USER dusty
EXPOSE 8765 8766
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/health',timeout=3)"
CMD ["python", "-m", "dusty"]
