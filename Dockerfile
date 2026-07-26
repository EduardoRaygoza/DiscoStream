FROM python:3.11-slim

# Install FFmpeg and system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-warn-script-location --no-cache-dir -r requirements.txt

# Copy application source code
COPY ./app /app/app

# Set default recordings and database directories
ENV RECORDINGS_DIR=/recordings
ENV DATABASE_DIR=/data

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]