FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    KEDRO_DISABLE_TELEMETRY=1

WORKDIR /app

COPY pyproject.toml ./
COPY src/ ./src/
RUN python -m pip install --no-cache-dir .

COPY conf/base/ ./conf/base/
COPY ai_student_impact_dataset.csv ./ai_student_impact_dataset.csv
RUN mkdir -p conf/local data/08_reporting

CMD ["kedro", "run"]
