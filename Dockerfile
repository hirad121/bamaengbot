# ________________ DEVELOPMENT ________________


# Use the official Python 3.10 image
FROM python:3.10-slim

# Set the working directory
WORKDIR /app

# Install system dependencies (for psycopg2, SQLite, audio editing)
RUN apt-get update -o Acquire::Retries=3 && \
    apt-get install -y --no-install-recommends \
        build-essential \
        libpq-dev \
        ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Copy the requirements and install first (for caching)
COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the app
COPY . .

ENV PYTHONPATH=/app

# Expose port for Flask
EXPOSE 8081

COPY start_dev.sh /start_dev.sh
RUN chmod +x /start_dev.sh
CMD ["/start_dev.sh"]
