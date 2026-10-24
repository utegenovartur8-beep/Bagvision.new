FROM python:3.12.11-slim-bookworm AS build
WORKDIR /app
ENV PIP_NO_CACHE_DIR=1 PYTHONUNBUFFERED=1
RUN python -m pip install --index-url https://download.pytorch.org/whl/cpu \
    torch==2.6.0+cpu torchvision==0.21.0+cpu
COPY deploy/neural-preview/requirements.txt /app/deploy/neural-preview/requirements.txt
RUN python -m pip install -r deploy/neural-preview/requirements.txt && python -m pip check
COPY backend /app/backend
COPY deploy/neural-preview/download_weights.py /app/deploy/neural-preview/download_weights.py
RUN python deploy/neural-preview/download_weights.py

FROM python:3.12.11-slim-bookworm
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
    OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
COPY --from=build /usr/local /usr/local
COPY --from=build /app/models /app/models
COPY backend /app/backend
COPY frontend /app/frontend
COPY deploy/neural-preview /app/deploy/neural-preview
RUN useradd --create-home --uid 10001 preview && mkdir /app/data && chown preview:preview /app/data
USER preview
EXPOSE 10000
CMD ["python", "deploy/neural-preview/start.py"]
