FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home passport && install -d -o passport /data
COPY server.py sql_status.py competencies.py ai_review.py accounts.py i18n.py migrate_i18n.py form.js controls.js book.js style.css ./
COPY fonts/ ./fonts/
USER passport
CMD ["uvicorn","server:app","--host","0.0.0.0","--port","8000","--no-proxy-headers"]
