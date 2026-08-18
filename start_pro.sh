#!/bin/bash
# ________________ PRODUCTION ________________

# Exit on any error
set -e

echo "🚀 Starting FastAPI app on port 8080..."

# Optional: wait briefly for Cloud SQL connection to be ready
if [ "$DB_TYPE" = "postgres" ]; then
  echo "⏳ Waiting for Cloud SQL to initialize..."
  sleep 3
fi

# Run Uvicorn in production mode (no reload, no debug)
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port 8080 \
  --workers 1 \
  --log-level info

