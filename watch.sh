#!/bin/bash

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WATCH_LOG="$PROJECT_DIR/ci-cd.log"

log() {
  echo -e "${BLUE}[$(date +'%Y-%m-%d %H:%M:%S')]${NC} $1" | tee -a "$WATCH_LOG"
}

error() {
  echo -e "${RED}[ERROR]${NC} $1" | tee -a "$WATCH_LOG"
}

success() {
  echo -e "${GREEN}[SUCCESS]${NC} $1" | tee -a "$WATCH_LOG"
}

health_check() {
  local max_retries=10
  local retry_count=0

  while [ $retry_count -lt $max_retries ]; do
    if curl -s http://localhost:8000/api/v1/health/ > /dev/null 2>&1; then
      success "Health check passed"
      return 0
    fi
    retry_count=$((retry_count + 1))
    sleep 1
  done

  error "Health check failed after $max_retries attempts"
  return 1
}

redeploy() {
  log "Detected changes, rebuilding Docker image..."

  cd "$PROJECT_DIR"

  # Rebuild and restart
  if docker-compose build && docker-compose up -d; then
    success "Docker image rebuilt and container restarted"

    if health_check; then
      success "API is healthy and running"
    else
      error "API failed health check after restart"
      docker-compose logs web | tail -20
    fi
  else
    error "Failed to rebuild Docker image"
    docker-compose logs web | tail -20
  fi
}

# Initial setup
log "Starting CI/CD watcher for exchange-rate-api..."
log "Watching directory: $PROJECT_DIR"
log "Log file: $WATCH_LOG"

# Check if inotifywait is available
if ! command -v inotifywait &> /dev/null; then
  error "inotifywait not found. Install it with: sudo apt-get install inotify-tools"
  echo -e "${YELLOW}Falling back to polling mode (slower, less efficient)${NC}"

  # Polling mode
  LAST_HASH=""
  while true; do
    CURRENT_HASH=$(find "$PROJECT_DIR" -type f \( -name "*.py" -o -name "*.txt" -o -name "Dockerfile" -o -name "docker-compose.yml" \) -newer "$WATCH_LOG" 2>/dev/null | md5sum | cut -d' ' -f1)

    if [ "$LAST_HASH" != "$CURRENT_HASH" ] && [ -n "$CURRENT_HASH" ]; then
      LAST_HASH="$CURRENT_HASH"
      sleep 2  # Wait a bit to catch multiple rapid changes
      redeploy
    fi

    sleep 5
  done
else
  # inotifywait mode (more efficient)
  while true; do
    inotifywait -r \
      --exclude "(__pycache__|\.git|venv|\.pyc|db\.sqlite3)" \
      -e modify,create,delete \
      -e "modify /rates" \
      -e "modify /config" \
      -e "modify /Dockerfile" \
      -e "modify /docker-compose.yml" \
      -e "modify /requirements.txt" \
      "$PROJECT_DIR" 2>/dev/null && {
      sleep 2  # Debounce: wait for multiple changes to settle
      redeploy
    }
  done
fi
