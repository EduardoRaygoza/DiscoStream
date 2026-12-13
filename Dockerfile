FROM python:3.11-slim

# Streamlink's Twitch plugin occasionally needs a Chromium client-integrity check.
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --create-home --shell /usr/sbin/nologin browser

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-warn-script-location --no-cache-dir -r requirements.txt

# Both the Python API and the CLI look for "chromium" on PATH.
COPY --chmod=755 docker/chromium /usr/local/bin/chromium
COPY docker/check_browser.py /app/check_browser.py
RUN python /app/check_browser.py

# Copy application source code
COPY ./app /app/app

# Set default recordings and database directories
ENV RECORDINGS_DIR=/recordings
ENV DATABASE_DIR=/data

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
