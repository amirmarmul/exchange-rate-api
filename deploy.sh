#!/bin/bash

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}=== Exchange Rate API Local Deployment ===${NC}"

# Stop existing containers if running
echo -e "${YELLOW}Stopping existing containers...${NC}"
docker-compose down 2>/dev/null || true

# Build the image
echo -e "${YELLOW}Building Docker image...${NC}"
docker-compose build

# Start the containers
echo -e "${YELLOW}Starting containers...${NC}"
docker-compose up -d

# Wait for the service to be ready
echo -e "${YELLOW}Waiting for API to be ready...${NC}"
for i in {1..30}; do
  if curl -s http://localhost:8000/api/v1/health/ > /dev/null 2>&1; then
    echo -e "${GREEN}✓ API is running at http://localhost:8000/api/v1/${NC}"
    echo -e "${GREEN}✓ Deployment successful!${NC}"
    exit 0
  fi
  echo -n "."
  sleep 1
done

echo -e "${RED}✗ API failed to start. Check logs:${NC}"
docker-compose logs web
exit 1
