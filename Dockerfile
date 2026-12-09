FROM python:3.11-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    TMPDIR=/app/tmp

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg fontconfig fonts-dejavu-core fonts-liberation \
    curl ca-certificates \
    && mkdir -p /usr/share/fonts/truetype/montserrat \
    && curl -sL "https://github.com/JulietaUla/Montserrat/raw/master/fonts/ttf/Montserrat-Black.ttf" -o /usr/share/fonts/truetype/montserrat/Montserrat-Black.ttf \
    && curl -sL "https://github.com/JulietaUla/Montserrat/raw/master/fonts/ttf/Montserrat-Bold.ttf" -o /usr/share/fonts/truetype/montserrat/Montserrat-Bold.ttf \
    && fc-cache -f -v \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN mkdir -p /app/data /app/tmp /app/music_cache /app/music_lib && chmod -R 777 /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chmod -R 777 /app

EXPOSE 8080
CMD sh -c "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1"
