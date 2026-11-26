FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8080

ENV APP_ENV=production DATABASE_PATH=/var/data/byma_monitor.db
CMD ["uvicorn", "monitor.api:app", "--host", "0.0.0.0", "--port", "8080"]
