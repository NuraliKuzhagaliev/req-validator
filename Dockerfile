FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 agent

COPY src ./src
COPY README.md .env.example ./
RUN mkdir -p /app/.reqvalidator_cache && chown -R agent /app

# Never bake secrets into the image: pass the key at run time (--env-file .env or -e GEMINI_API_KEY=...).
USER agent
ENTRYPOINT ["python", "-m", "reqvalidator"]
CMD ["--help"]
