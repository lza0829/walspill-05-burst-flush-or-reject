FROM python:3.11-slim
WORKDIR /app
COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY engine /app/engine
COPY harness /app/harness
COPY backend/app /app/app
ENV PYTHONPATH=/app
ENV WALSPILL_DATA=/data/store
EXPOSE 13900
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "13900"]
