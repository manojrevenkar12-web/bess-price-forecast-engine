FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
COPY config ./config
COPY reports ./reports
RUN pip install --no-cache-dir ".[aws,postgres]"
ENTRYPOINT ["bpfe"]
