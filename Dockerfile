FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home chat && mkdir -p /data && chown chat:chat /data
COPY api api
COPY storage storage
COPY llm llm
COPY ui ui
COPY chat.py .
COPY .streamlit .streamlit
USER chat
CMD ["python", "-m", "uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
