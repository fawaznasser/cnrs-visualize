FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    cdo \
    gdal-bin \
    libgdal-dev \
    libgeos-dev \
    libproj-dev \
    libexpat1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DEFAULT_TIMEOUT=300 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app:/app/vendor/door

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --retries 10 --timeout 300 --upgrade pip setuptools wheel \
    && pip install --no-cache-dir --retries 10 --timeout 300 "GDAL==$(gdal-config --version)" \
    && pip install --no-cache-dir --retries 10 --timeout 300 -r requirements.txt

COPY backend/app ./app
COPY backend/scripts ./scripts
COPY vendor/door ./vendor/door

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
