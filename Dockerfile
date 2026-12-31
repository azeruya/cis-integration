FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN groupadd --system cis \
    && useradd --system --gid cis --create-home cis \
    && chown cis:cis /app

COPY --chown=cis:cis app/ ./app/

USER cis

EXPOSE 8000 2575

CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]