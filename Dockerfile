FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=CST-8
WORKDIR /opt/classroom
COPY app/ ./app/
EXPOSE 8080
CMD ["python", "-B", "app/railway_entry.py"]
