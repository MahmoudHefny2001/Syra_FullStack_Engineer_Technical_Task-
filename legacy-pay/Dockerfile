FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home app \
    && install -d -o app -g app /var/lib/legacy-pay
COPY . .
USER app
EXPOSE 8000
CMD ["uvicorn", "legacy_pay.api:app", "--host", "0.0.0.0", "--port", "8000"]
