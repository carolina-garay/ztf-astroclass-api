FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1

WORKDIR /srv

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --uid 10001 --create-home astro

COPY pyproject.toml .
COPY astroclass ./astroclass

RUN pip install --no-cache-dir --no-deps .

USER 10001

EXPOSE 8081

CMD ["uvicorn", "astroclass.api:app", "--host", "0.0.0.0", "--port", "8081", "--workers", "1"]
