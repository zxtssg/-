FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py forensics.py migrate.py ./
COPY case_data ./case_data
ENV PYTHONUNBUFFERED=1 AUTO_CREATE_SCHEMA=0
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
