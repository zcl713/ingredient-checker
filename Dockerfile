FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py ./app.py
COPY src ./src
COPY data ./data
ENV PYTHONPATH=/app/src PYTHONUNBUFFERED=1 \
    GOOGLE_GENAI_USE_VERTEXAI=true
# Cloud Run sets PORT. Gemini is reached through Vertex AI with the service account, so no key is stored.
CMD exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8080}
