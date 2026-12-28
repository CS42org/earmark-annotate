# Built from the project folder:  docker compose -f deploy/compose.yaml build
FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY web/ ./
RUN APM_WEB_OUT=/out npm run build

FROM python:3.14-slim
# SMART=0 leaves out Smart select and Transcribe, for a small server.
ARG SMART=1
WORKDIR /app
COPY server/requirements.txt server/requirements-smart.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
 && if [ "$SMART" = 1 ]; then pip install --no-cache-dir -r requirements-smart.txt; fi
COPY server/apm ./apm
COPY --from=web /out ./apm/web
RUN useradd --uid 10001 --no-create-home app && install -d -o app -g app -m 700 /data /secret
USER app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 APM_LOCAL=0 APM_HOST=0.0.0.0 APM_PORT=4242 APM_DATA=/data APM_SECRET_FILE=/secret/secret.key HOME=/data
EXPOSE 4242
CMD ["python", "-m", "apm"]
