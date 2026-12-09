FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN useradd --create-home --shell /bin/bash dcpurge

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py config.py ./
COPY commands/ ./commands/
COPY services/ ./services/
COPY utils/ ./utils/

USER dcpurge

CMD ["python", "bot.py"]
