FROM python:3.11-slim

RUN --mount=type=secret,id=local_ca,required=false \
    if [ -f /run/secrets/local_ca ]; then \
        cp /run/secrets/local_ca /usr/local/share/ca-certificates/local-ca.crt; \
        update-ca-certificates; \
    fi \
    && apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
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
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    PYTHONPATH=/app:/app/vendor/door

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --retries 10 --timeout 300 --upgrade pip setuptools wheel \
    && pip install --no-cache-dir --retries 10 --timeout 300 "GDAL==$(gdal-config --version)" \
    && pip install --no-cache-dir --retries 10 --timeout 300 -r requirements.txt

COPY backend/app ./app
COPY backend/scripts ./scripts
COPY backend/tests ./tests
COPY config ./config
COPY vendor/door ./vendor/door

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
