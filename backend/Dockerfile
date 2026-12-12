ARG PYTHON_BASE_IMAGE=public.ecr.aws/docker/library/python:3.12-slim
FROM ${PYTHON_BASE_IMAGE}
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py forensics.py stereo_locator.py stereo_locator_v2.py stereo_locator_v2_fusion.py stereo_light_ranker.py stereo_locator_snr_model.py stereo_snr_model.json migrate.py ./
COPY stereo_locator_adaptive.py stereo_adaptive_ranker.py stereo_track_*.py stereo_track_models.json ./
COPY weak90_runtime ./weak90_runtime
COPY demo_case.py ./demo_case.py
COPY phase2a_telemetry.py phase2a_metrics.py phase2a_kube_exporter.py phase2a_export.py ./
COPY case_data ./case_data
ENV PYTHONUNBUFFERED=1 AUTO_CREATE_SCHEMA=0
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
