# ShopMate AI: ONE image that runs the FastAPI backend (internal) and the Streamlit UI
# (port 7860; on AWS, Caddy in front of it adds HTTPS). scripts/start.sh starts both.
#
# Built by GitHub Actions (CI) and on the AWS server (deploy/aws).
# Base images are pinned to an exact version AND its digest (like the CI actions): a tag
# can be moved to other content, a digest can't, so this file always builds on the same base.

FROM python:3.12.16-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

# Copy only the uv binary, using the version pinned in CI.
COPY --from=ghcr.io/astral-sh/uv:0.13.6@sha256:af22a52f5eafef3d78e551599d405c02df61919d18028f0cea8eda93bc9986d0 /uv /usr/local/bin/uv

# The user the app runs as (see USER at the end): never root. Id 1000 is the usual first
# normal user (and what many hosts expect). Everything below is installed by root, so the
# app can READ its code, libraries and model but can't change them.
RUN useradd --create-home --uid 1000 shopmate

WORKDIR /app

# uv: use this image's Python instead of downloading another one.
ENV UV_PYTHON_DOWNLOADS=never
# uv: no download cache inside the image (it would only make the image bigger).
ENV UV_NO_CACHE=1
# uv: compile .py files to bytecode now, so the app starts faster after a restart.
ENV UV_COMPILE_BYTECODE=1
# The virtual environment's programs (python, uvicorn, streamlit) come first on PATH.
ENV PATH="/app/.venv/bin:$PATH"
# Where Hugging Face libraries (sentence-transformers) keep downloaded models.
ENV HF_HOME=/app/models
# Print logs immediately instead of buffering them, so `docker compose logs` is live.
ENV PYTHONUNBUFFERED=1

# 1. The libraries, without our own code. Docker reuses this big layer (~1 GB, mostly
#    PyTorch) as long as pyproject.toml and uv.lock don't change, so a code change
#    doesn't reinstall everything.
#    --locked: fail if uv.lock is out of date.  --no-dev: no pytest, ruff or fpdf2.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project

# 2. The embedding model (~470 MB), downloaded now so the app never downloads anything
#    when it starts. Done before copying our code on purpose: a code change doesn't
#    re-download it.
ARG EMBEDDING_MODEL=intfloat/multilingual-e5-small
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('${EMBEDDING_MODEL}', device='cpu')"
# The app uses exactly the model baked in above, and never contacts Hugging Face at
# runtime: with a different EMBEDDING_MODEL it fails at startup instead of downloading.
ENV EMBEDDING_MODEL=${EMBEDDING_MODEL}
ENV HF_HUB_OFFLINE=1

# 3. Our code: the shopmate package (installed into .venv as a normal package, not a
#    link back to src/), then the UI, its settings and the start script.
COPY src ./src
RUN uv sync --locked --no-dev --no-editable
COPY ui ./ui
COPY .streamlit/config.toml ./.streamlit/config.toml
COPY scripts/start.sh ./scripts/start.sh

USER shopmate
EXPOSE 7860
CMD ["bash", "scripts/start.sh"]
