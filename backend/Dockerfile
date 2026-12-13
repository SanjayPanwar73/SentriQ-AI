FROM node:24-bookworm-slim AS console
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 SENTRIQ_STATE_DIR=/var/lib/sentriq
RUN useradd --system --uid 10001 --create-home sentriq && mkdir /var/lib/sentriq && chown sentriq:sentriq /var/lib/sentriq
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ backend/
COPY alembic.ini ./
COPY --from=console /build/dist frontend/dist
USER sentriq
EXPOSE 8000
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
