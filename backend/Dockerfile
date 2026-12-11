ARG PYTHON_BASE_IMAGE=public.ecr.aws/docker/library/python:3.12-slim
FROM ${PYTHON_BASE_IMAGE}
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py forensics.py migrate.py phase2a_telemetry.py phase2a_metrics.py phase2a_kube_exporter.py phase2a_export.py ./
COPY case_data ./case_data
ENV PYTHONUNBUFFERED=1 AUTO_CREATE_SCHEMA=0
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
