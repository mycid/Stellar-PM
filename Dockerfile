FROM python:3.12-slim
WORKDIR /app
COPY *.py ./
COPY web ./web
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 STELLAR_SECURE_COOKIE=1 PORT=10000 STELLAR_DATA_DIR=/data
VOLUME /data
EXPOSE 10000
CMD ["python", "stellar_server.py", "--host", "0.0.0.0", "--no-browser"]
