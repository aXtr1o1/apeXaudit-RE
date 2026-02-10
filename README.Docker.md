# Docker Deployment Guide - apeXaudit-RE

## Quick Start (One Command)

```bash
docker-compose up -d
```

That's it! The entire system (backend + frontend) will be running at:
- **Frontend**: http://localhost:3000
- **Backend API**: http://localhost:8000

---

## Prerequisites

### Required Software
- **Docker**: Version 20.10 or higher
- **Docker Compose**: Version 2.0 or higher

### Installation

**macOS** (using Homebrew):
```bash
brew install --cask docker
```

**Linux** (Ubuntu/Debian):
```bash
# Install Docker
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh

# Install Docker Compose
sudo apt-get update
sudo apt-get install docker-compose-plugin
```

**Windows**:
- Download and install [Docker Desktop for Windows](https://www.docker.com/products/docker-desktop)

### Verify Installation
```bash
docker --version
docker-compose --version
```

---

## Setup Instructions

### 1. Clone the Repository (if not already done)
```bash
git clone <repository-url>
cd apeXaudit-RE
```

### 2. Configure Environment Variables

Copy the example environment file:
```bash
cp .env.example .env
```

Edit `.env` and add your API keys:
```bash
nano .env  # or use your preferred editor
```

**Required Variables**:
- `SONIOX_API_KEY` - Your Soniox API key for transcription
- `AZURE_KEY` or `OPENAI_API_KEY` - OpenAI/Azure OpenAI key for scoring
- `AZURE_ENDPOINT` - Your Azure OpenAI endpoint (if using Azure)

**Optional Variables**:
- `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` - For SageMaker integration
- `ELEVENLABS_API_KEY` - For ElevenLabs TTS (if needed)

### 3. Build and Start Services

**Option A: Build and start in one command**
```bash
docker-compose up -d
```

**Option B: Build first, then start**
```bash
# Build images
docker-compose build

# Start services
docker-compose up -d
```

The `-d` flag runs containers in detached mode (background).

### 4. Verify Services are Running

Check container status:
```bash
docker-compose ps
```

You should see both `apexaudit-backend` and `apexaudit-frontend` with status "Up" and "healthy".

View logs:
```bash
# All services
docker-compose logs -f

# Backend only
docker-compose logs -f backend

# Frontend only
docker-compose logs -f frontend
```

---

## Usage

### Access the Application

1. Open your browser and navigate to: **http://localhost:3000**
2. You should see the apeXaudit-RE interface with the 4-step pipeline
3. Upload an audio file and watch the transcription happen in real-time
4. Generate reports and view AI scoring

### API Documentation

The backend API is accessible at: **http://localhost:8000**

View API documentation:
- Swagger UI: http://localhost:8000/docs (if enabled)
- Root endpoint: http://localhost:8000/ (shows available endpoints)

---

## Management Commands

### Stop Services
```bash
docker-compose down
```

### Stop and Remove Volumes (clears temporary data)
```bash
docker-compose down -v
```

### Restart Services
```bash
docker-compose restart
```

### Restart Specific Service
```bash
docker-compose restart backend
# or
docker-compose restart frontend
```

### View Real-time Logs
```bash
docker-compose logs -f
```

### Execute Commands Inside Container
```bash
# Backend container
docker-compose exec backend bash

# Frontend container
docker-compose exec frontend sh
```

### Rebuild After Code Changes
```bash
# Rebuild and restart
docker-compose up -d --build

# Rebuild specific service
docker-compose up -d --build backend
```

---

## Troubleshooting

### Issue: Containers won't start

**Check logs**:
```bash
docker-compose logs backend
docker-compose logs frontend
```

**Common causes**:
- Missing or invalid environment variables in `.env`
- Port conflicts (8000 or 3000 already in use)
- Insufficient Docker resources (memory/CPU)

**Solution**:
1. Verify `.env` file has all required keys
2. Check if ports are available: `lsof -i :8000` and `lsof -i :3000`
3. Increase Docker Desktop resources (Settings → Resources)

---

### Issue: Backend health check failing

**Check backend logs**:
```bash
docker-compose logs backend
```

**Common causes**:
- Invalid API keys (Soniox, OpenAI/Azure)
- Missing dependencies
- Application crash on startup

**Solution**:
1. Verify API keys are correct in `.env`
2. Check logs for specific error messages
3. Try rebuilding: `docker-compose up -d --build backend`

---

### Issue: Frontend can't connect to backend

**Check network**:
```bash
docker network inspect apexaudit-network
```

**Common causes**:
- Backend not running or unhealthy
- CORS issues
- Wrong API URL in frontend

**Solution**:
1. Ensure backend is healthy: `docker-compose ps`
2. Check backend logs for CORS errors
3. Verify `REACT_APP_API_URL` in `docker-compose.yml`

---

### Issue: "Permission denied" errors

**Solution**:
```bash
# Add your user to docker group (Linux)
sudo usermod -aG docker $USER
newgrp docker

# Or run with sudo (not recommended for production)
sudo docker-compose up -d
```

---

### Issue: Out of disk space

**Clean up Docker resources**:
```bash
# Remove unused containers, networks, images
docker system prune -a

# Remove unused volumes
docker volume prune
```

---

### Issue: Slow build times

**Enable BuildKit** (faster builds):
```bash
export DOCKER_BUILDKIT=1
docker-compose build
```

**Use build cache**:
```bash
# Don't use --no-cache unless necessary
docker-compose build
```

---

## Production Deployment

### Security Recommendations

1. **Environment Variables**: Use Docker secrets or external secrets manager
   ```bash
   # Example with Docker secrets
   docker secret create soniox_key /path/to/soniox_key.txt
   ```

2. **CORS Configuration**: Update `api/main.py` to restrict origins
   ```python
   allow_origins=["https://yourdomain.com"]
   ```

3. **HTTPS/TLS**: Use a reverse proxy (Nginx, Traefik) for SSL termination

4. **Resource Limits**: Adjust in `docker-compose.yml` based on your needs

5. **Logging**: Configure log rotation and centralized logging

### Scaling

**Horizontal scaling** (multiple backend instances):
```yaml
backend:
  deploy:
    replicas: 3
```

**Load balancing**: Add Nginx or Traefik as reverse proxy

---

## File Structure

```
apeXaudit-RE/
├── Dockerfile.backend       # Backend container definition
├── Dockerfile.frontend      # Frontend container definition
├── docker-compose.yml       # Orchestration configuration
├── nginx.conf              # Nginx configuration for frontend
├── .dockerignore           # Files to exclude from build
├── .env                    # Environment variables (not in git)
├── .env.example            # Template for environment variables
├── requirements.txt        # Python dependencies (optimized)
├── api/                    # Backend source code
├── ui/                     # Frontend source code
└── fuel-docs/              # Project knowledge base
```

---

## Maintenance

### Update Dependencies

**Backend**:
1. Update `requirements.txt`
2. Rebuild: `docker-compose up -d --build backend`

**Frontend**:
1. Update `ui/package.json`
2. Rebuild: `docker-compose up -d --build frontend`

### Backup Data

**Backup volumes**:
```bash
# Backup audio_temp volume
docker run --rm -v apexaudit-re_audio_temp:/data -v $(pwd):/backup alpine tar czf /backup/audio_temp_backup.tar.gz /data
```

**Restore volumes**:
```bash
docker run --rm -v apexaudit-re_audio_temp:/data -v $(pwd):/backup alpine tar xzf /backup/audio_temp_backup.tar.gz -C /
```

---

## Performance Tuning

### Backend Optimization
- Increase worker processes in uvicorn (for production)
- Adjust memory limits in `docker-compose.yml`
- Use Redis for caching (future enhancement)

### Frontend Optimization
- Enable gzip compression (already configured in nginx.conf)
- Use CDN for static assets (production)
- Implement service worker for offline support

---

## Monitoring

### Health Checks

Both services have built-in health checks:
```bash
# Check health status
docker-compose ps

# Manual health check
curl http://localhost:8000/
curl http://localhost:3000/health
```

### Resource Usage

Monitor container resources:
```bash
docker stats
```

---

## Support

For issues or questions:
1. Check logs: `docker-compose logs -f`
2. Review this documentation
3. Check the main [README.md](README.md) for application-specific details
4. Open an issue on the project repository

---

## Differences from PM2 Deployment

| Aspect | PM2 | Docker |
|--------|-----|--------|
| **Startup** | `pm2 start ecosystem.config.js` | `docker-compose up -d` |
| **Dependencies** | Manual installation | Automated in Dockerfile |
| **Isolation** | Process-level | Container-level |
| **Portability** | OS-dependent | OS-independent |
| **Scaling** | Manual | Declarative (docker-compose) |
| **Environment** | Host machine | Isolated containers |

---

## Migration from PM2

If you're currently using PM2:

1. **Stop PM2 processes**:
   ```bash
   pm2 stop all
   pm2 delete all
   ```

2. **Start Docker services**:
   ```bash
   docker-compose up -d
   ```

3. **Verify everything works**

4. **Optional**: Keep PM2 as fallback until Docker is stable

---

## License

Same as the main project. See [LICENSE](LICENSE) for details.
