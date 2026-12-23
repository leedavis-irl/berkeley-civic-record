# Berkeley Civic Connector — Hugging Face Spaces (Docker SDK) image.
# The Space repo root should contain: app.py, sources.py, requirements.txt,
# Dockerfile, README.md (with the HF frontmatter in server/README.md).
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

ENV PORT=7860
ENV CACHE_DIR=/tmp/civic-connector-cache
EXPOSE 7860

CMD ["python", "app.py"]
