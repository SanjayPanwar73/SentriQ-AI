FROM python:3.13-slim
WORKDIR /app
RUN pip install --no-cache-dir fastapi==0.139.2 uvicorn==0.51.0
COPY backend/__init__.py backend/fieldwork.py backend/
COPY demo-api/demo.py .
USER 65534:65534
CMD ["uvicorn", "demo:app", "--host", "0.0.0.0", "--port", "8010", "--no-access-log"]
