FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/data/hf_cache

WORKDIR /app

# Create a non-root user for running the API
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser

COPY requirements.txt .
# Install CPU-only PyTorch first so builds never require NVIDIA/CUDA GPUs.
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "torch>=2.5.0,<2.10.0" \
    && pip install --no-cache-dir -r requirements.txt

COPY app ./app

RUN mkdir -p /data/chroma /data/hf_cache && chown -R appuser:appgroup /app /data/chroma /data/hf_cache
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
