FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DGD_BIND=0.0.0.0
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY assets/ assets/
COPY server.py catalog.py blocks.py writer.py approval_review.py reuse.py workflow.py sources.py ./
USER 10001:10001
EXPOSE 8791
CMD ["python","server.py","http"]
