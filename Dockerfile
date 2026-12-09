FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY ipfs_node ./ipfs_node
COPY uploader ./uploader
COPY tests ./tests
CMD ["uvicorn", "ipfs_node.main:app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8000"]
