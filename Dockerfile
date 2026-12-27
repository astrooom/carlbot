FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY carlbot ./carlbot
RUN pip install --no-cache-dir . && useradd --uid 1000 carlbot && mkdir data && chown carlbot data
USER carlbot
ENV HOST=0.0.0.0 PORT=8420 DATA_DIR=/app/data
CMD ["python", "-m", "carlbot.web"]
