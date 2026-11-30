# Wnesny: optional Docker bonus. Build and run commands are in README.md, section "Docker (optional)".
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FLASK_CONFIG=development \
    DATABASE_URL=sqlite:////data/wnesny.db

WORKDIR /app

# The web application only. The analysis packages (notebooks, ai_lab experiments) stay outside the image:
# install evaluation/requirements-analysis.txt locally to run them.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chmod +x docker/entrypoint.sh \
    && useradd --create-home appuser \
    && mkdir -p /data \
    && chown -R appuser:appuser /data /app
USER appuser

VOLUME ["/data"]
EXPOSE 5000

ENTRYPOINT ["docker/entrypoint.sh"]
CMD ["flask", "--app", "run", "run", "--host", "0.0.0.0", "--port", "5000"]
