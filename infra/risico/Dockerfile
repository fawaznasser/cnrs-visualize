FROM rust:1.88-bookworm AS risico-builder

ARG RISICO_REPOSITORY_URL=https://github.com/CIMAFoundation/risico-2023.git
ARG RISICO_COMMIT=7b3dff7ace2f56b2048a8f7e341966f7bdfd3ab5

RUN --mount=type=secret,id=local_ca,required=false \
    if [ -f /run/secrets/local_ca ]; then \
        cp /run/secrets/local_ca /usr/local/share/ca-certificates/local-ca.crt; \
        update-ca-certificates; \
    fi \
    && apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    cmake \
    libhdf5-dev \
    libnetcdf-dev \
    pkg-config \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY infra/risico/SOURCE_PINS /src/SOURCE_PINS
COPY vendor/risico-2023 /src/risico
COPY vendor/cftime-rs-no-cdylib /src/cftime-rs-no-cdylib
RUN grep -F "risico-2023 source v1.0.6 ${RISICO_COMMIT}" /src/SOURCE_PINS \
    && cd /src/risico \
    && cargo generate-lockfile \
    && cargo build --release --locked --features build-binary

FROM python:3.11-slim-bookworm

RUN --mount=type=secret,id=local_ca,required=false \
    if [ -f /run/secrets/local_ca ]; then \
        cp /run/secrets/local_ca /usr/local/share/ca-certificates/local-ca.crt; \
        update-ca-certificates; \
    fi \
    && apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    cdo \
    gdal-bin \
    libexpat1 \
    libgdal-dev \
    libgeos-dev \
    libhdf5-103-1 \
    libnetcdf19 \
    libproj-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DEFAULT_TIMEOUT=300 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    PYTHONPATH=/app:/app/vendor/door \
    RISICO_EXECUTABLE=/usr/local/bin/risico-2023

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --retries 10 --timeout 300 --upgrade pip setuptools wheel \
    && pip install --no-cache-dir --retries 10 --timeout 300 "GDAL==$(gdal-config --version)" \
    && pip install --no-cache-dir --retries 10 --timeout 300 -r requirements.txt

COPY --from=risico-builder /src/risico/target/release/risico-2023 /usr/local/bin/risico-2023
COPY backend/app ./app
COPY backend/scripts ./scripts
COPY backend/tests ./tests
COPY config ./config
COPY vendor/door ./vendor/door

CMD ["celery", "-A", "app.worker.celery_app", "worker", "-l", "info"]
