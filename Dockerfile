FROM python:3.12-slim
WORKDIR /app
COPY main.py .
RUN pip install --no-cache-dir aiogram==3.15.0 apscheduler aiohttp
CMD ["python", "main.py"]
