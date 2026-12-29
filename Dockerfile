FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src MAILDESK_CONFIG=/app/config.yaml MAILDESK_DB=/data/maildesk.db
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
RUN useradd --uid 10001 --no-create-home desk && mkdir /data && chown desk /data
USER desk
ENTRYPOINT ["python", "-m", "maildesk"]
CMD ["worker"]
