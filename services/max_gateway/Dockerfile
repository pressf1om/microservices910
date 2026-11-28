FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /code
COPY requirements-lock.txt /code/
RUN pip install --no-cache-dir -r requirements-lock.txt
RUN useradd --uid 10001 --create-home app && mkdir /data && chown app:app /data
COPY common /code/common
COPY services/__init__.py /code/services/__init__.py
COPY services/max_gateway /code/services/max_gateway
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8000')+'/health',timeout=3)"
CMD ["sh", "-c", "uvicorn services.max_gateway.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
