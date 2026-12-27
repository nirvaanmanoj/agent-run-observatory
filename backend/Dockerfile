FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /srv

COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir . && useradd --system app
USER app

# Hosting providers choose the port through PORT.
ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "python -m app.migrate && exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port $PORT"]
