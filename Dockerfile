# Container for the SpaceSync API (api/layout_api.py).
# Build and run locally:
#   docker build -t spacesync-api .
#   docker run -p 8000:8000 spacesync-api
# Then open http://localhost:8000/docs
FROM python:3.11-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

# CPU-only PyTorch: the server has no GPU, and this wheel is a fraction of the size.
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu
COPY api/requirements.txt api/requirements.txt
RUN pip install -r api/requirements.txt

# Only what the API reads at runtime (see .dockerignore for what's left out).
COPY api/ api/
COPY environment/ environment/
COPY datasets/catalog.py datasets/catalog.csv datasets/media_manifest.json* datasets/

# Hosts like Render pass the port in $PORT; default to 8000 locally.
CMD ["sh", "-c", "uvicorn api.layout_api:app --host 0.0.0.0 --port ${PORT:-8000}"]
