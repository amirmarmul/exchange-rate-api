# Local Deployment & CI/CD Guide

This guide covers setting up the exchange-rate-api for local deployment with automatic CI/CD updates.

## Quick Start (3 Steps)

### 1. Initial Deployment

```bash
cd /home/amirmarmul/.buzz/REPOS/exchange-rate-api
./deploy.sh
```

This will:
- Stop any existing containers
- Build the Docker image
- Start the API container
- Verify the API is running

The API will be available at: **http://localhost:8000/api/v1/**

### 2. Start the CI/CD Watcher

In a new terminal:

```bash
cd /home/amirmarmul/.buzz/REPOS/exchange-rate-api
./watch.sh
```

This watcher will:
- Monitor for changes in Python files, Dockerfile, and requirements
- Automatically rebuild the Docker image on changes
- Restart the container
- Run health checks to ensure the API stays online
- Log all activity to `ci-cd.log`

### 3. Make Changes & Watch Them Deploy

Edit any Python files, requirements.txt, or Docker config. The watcher will:
1. Detect the change
2. Rebuild the image
3. Restart the container
4. Verify health
5. Log the entire process

## Project Structure

```
exchange-rate-api/
├── deploy.sh          # One-time deployment script
├── watch.sh           # CI/CD watcher for auto-updates
├── DEPLOYMENT.md      # This file
├── docker-compose.yml # Docker setup
├── Dockerfile         # Image definition
├── requirements.txt   # Python dependencies
├── manage.py          # Django CLI
├── config/            # Django config
├── rates/             # API app
└── .git/              # Git repository
```

## Git Workflow

All changes are tracked in git:

```bash
# See changes
git status

# Commit changes
git add <file>
git commit -m "your commit message"

# View history
git log --oneline
```

The watcher will auto-deploy on git-committed changes.

## Health Monitoring

Check API health anytime:

```bash
curl http://localhost:8000/api/v1/health/
```

Expected response:
```json
{
  "status": "ok",
  "cache_healthy": true,
  "last_update": "2026-08-07T10:00:00Z",
  "supported_currencies": ["EUR", "GBP", "JPY", "SGD", "IDR"]
}
```

## Always-Running Setup

The API is configured to stay up 24/7 on this machine with no manual restarts:

- **`restart: always`** on both `web` and `redis` services in `docker-compose.yml` — Docker restarts either container automatically if it crashes or exits, and restarts it again after the machine reboots (regardless of whether it was manually stopped before shutdown).
- **Docker daemon starts on boot** — `systemctl is-enabled docker` is already `enabled` on this machine, so `dockerd` comes up automatically at boot and re-launches any container with a `restart: always` policy.

Net effect: once `./deploy.sh` has been run once, the API survives crashes, container restarts, and full PC reboots with zero manual steps. No alerting is configured — check status manually via `docker-compose ps` or `curl http://localhost:8000/api/v1/health/`.

## Docker Management

### View running containers

```bash
docker ps | grep exchange-rate
```

### View logs

```bash
# Tail live logs
docker-compose logs -f web

# Last 50 lines
docker-compose logs web | tail -50
```

### Restart manually

```bash
docker-compose restart web
```

### Stop all services

```bash
docker-compose down
```

### Rebuild everything from scratch

```bash
docker-compose down
./deploy.sh
```

## Troubleshooting

### CI/CD Watcher Not Detecting Changes

**Solution 1:** Install inotify-tools for faster change detection:
```bash
sudo apt-get install inotify-tools
```

**Solution 2:** Use polling mode (slower, always available):
- The watcher automatically falls back to polling if inotify is not available
- Polling checks every 5 seconds

### API Not Responding (503 error)

1. Check container status:
```bash
docker-compose ps
```

2. View logs:
```bash
docker-compose logs web
```

3. Restart:
```bash
docker-compose restart web
```

### Port 8000 Already in Use

Find and stop the process:
```bash
sudo lsof -i :8000
sudo kill -9 <PID>
```

Or use a different port:
```bash
docker-compose -f docker-compose.yml -f docker-compose.override.yml up -d
# Edit docker-compose.override.yml to map to a different port
```

## Advanced: Manual Testing

### Test via curl

```bash
# Get all rates
curl http://localhost:8000/api/v1/rates/

# Convert currency
curl "http://localhost:8000/api/v1/convert/?from=USD&to=EUR&amount=100"

# Check health
curl http://localhost:8000/api/v1/health/
```

### Test via Python

```python
import requests

# Test convert endpoint
resp = requests.get(
    'http://localhost:8000/api/v1/convert/',
    params={'from': 'USD', 'to': 'EUR', 'amount': 50}
)
print(resp.json())
```

## Persistent Monitoring (Optional)

To keep the watcher running even after closing the terminal, use a terminal multiplexer:

### Using tmux

```bash
tmux new-session -d -s "exchange-rate-watcher" "cd /home/amirmarmul/.buzz/REPOS/exchange-rate-api && ./watch.sh"
```

Check status:
```bash
tmux attach-session -t "exchange-rate-watcher"
```

Kill session:
```bash
tmux kill-session -t "exchange-rate-watcher"
```

### Using screen

```bash
screen -S exchange-rate-watcher -d -m bash -c "cd /home/amirmarmul/.buzz/REPOS/exchange-rate-api && ./watch.sh"
```

## Key Files

| File | Purpose |
|------|---------|
| `deploy.sh` | Initial one-time deployment |
| `watch.sh` | CI/CD watcher for auto-updates |
| `docker-compose.yml` | Multi-container orchestration |
| `Dockerfile` | Python/Django image definition |
| `.gitignore` | Files to exclude from git |
| `ci-cd.log` | Watcher activity log |

## Summary

- **Deploy once:** `./deploy.sh`
- **Watch for changes:** `./watch.sh` (in another terminal)
- **Commit changes:** `git commit ...`
- **That's it!** The watcher auto-rebuilds and restarts

Your exchange-rate-api is now running with continuous deployment. 🚀
