FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV CACHE_DIR=/cache
EXPOSE 8000
# one worker so the data cache is shared; threads + long timeout because the government API can be slow
CMD ["gunicorn", "-b", "0.0.0.0:8000", "--workers", "1", "--threads", "8", "--timeout", "180", "app:app"]
