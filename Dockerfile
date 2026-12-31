FROM python:3.14-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY kandilli ./kandilli
RUN pip install --no-cache-dir .
USER nobody
CMD ["uvicorn", "kandilli.api:app", "--host", "0.0.0.0", "--port", "8000"]
