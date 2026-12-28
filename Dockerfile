FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.13-slim
RUN useradd -m app
WORKDIR /srv
COPY backend/requirements.txt backend/
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend backend
COPY --from=web /web/dist frontend/dist
COPY start.sh /start.sh
RUN chmod 755 /start.sh
WORKDIR /srv/backend
EXPOSE 8000
# One worker on purpose: the refresh schedule and model cache live in the process.
ENTRYPOINT ["/start.sh"]
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
