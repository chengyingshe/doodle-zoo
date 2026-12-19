FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
# PyPI mirror: direct files.pythonhosted.org downloads from the production
# server are slow enough to time out image builds; the mirror keeps
# tag-triggered deploys reliable.
ENV PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
COPY requirements.txt .
RUN pip install --no-cache-dir uv && uv pip install --system --no-cache -r requirements.txt
# world-harness is pinned by the git submodule at backend/vendor/world-harness.
COPY vendor/world-harness ./vendor/world-harness
RUN uv pip install --system --no-deps ./vendor/world-harness
ENV PYTHONPATH=/app:/app/vendor/world-harness/src
COPY app ./app
COPY alembic.ini .
COPY alembic ./alembic
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
