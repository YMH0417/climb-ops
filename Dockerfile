FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PANEL_DATA_DIR=/app/data \
    PANEL_PORT=8088

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py set_password.py ./
COPY core/ ./core/
COPY services/ ./services/
COPY routes/ ./routes/
COPY templates/ ./templates/
COPY static/ ./static/

VOLUME ["/app/data"]
EXPOSE 8088

CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PANEL_PORT:-8088} --workers 1 --no-server-header"]
