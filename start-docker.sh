#!/bin/bash

# Quick Start Script for apeXaudit-RE Docker Deployment
# This script automates the entire setup process

set -e  # Exit on error

echo "🚀 apeXaudit-RE Docker Quick Start"
echo "=================================="
echo ""

# Check if Docker is installed
if ! command -v docker &> /dev/null; then
    echo "❌ Docker is not installed!"
    echo "Please install Docker Desktop from: https://www.docker.com/products/docker-desktop"
    exit 1
fi

# Check if Docker daemon is running
if ! docker info &> /dev/null; then
    echo "❌ Docker daemon is not running!"
    echo "Please start Docker Desktop and try again."
    exit 1
fi

echo "✅ Docker is installed and running"
echo ""

# Check if .env file exists
if [ ! -f .env ]; then
    echo "⚠️  .env file not found!"
    echo "Creating .env from .env.example..."
    cp .env.example .env
    echo ""
    echo "⚠️  IMPORTANT: Please edit .env file and add your API keys:"
    echo "   - SONIOX_API_KEY"
    echo "   - AZURE_KEY or OPENAI_API_KEY"
    echo "   - AZURE_ENDPOINT (if using Azure)"
    echo ""
    echo "After editing .env, run this script again."
    exit 1
fi

echo "✅ .env file found"
echo ""

# Validate docker-compose.yml
echo "🔍 Validating Docker Compose configuration..."
if ! docker-compose config > /dev/null 2>&1; then
    echo "❌ Invalid docker-compose.yml configuration!"
    exit 1
fi
echo "✅ Docker Compose configuration is valid"
echo ""

# Build images
echo "🏗️  Building Docker images..."
echo "This may take a few minutes on first run..."
docker-compose build

echo ""
echo "✅ Docker images built successfully"
echo ""

# Start services
echo "🚀 Starting services..."
docker-compose up -d

echo ""
echo "✅ Services started successfully!"
echo ""

# Wait for services to be healthy
echo "⏳ Waiting for services to be healthy..."
sleep 5

# Check service status
echo ""
echo "📊 Service Status:"
docker-compose ps

echo ""
echo "✅ Deployment Complete!"
echo ""
echo "🌐 Access the application:"
echo "   Frontend: http://localhost:3000"
echo "   Backend:  http://localhost:8000"
echo ""
echo "📝 Useful commands:"
echo "   View BOTH logs:   docker-compose logs -f"
echo "   View Backend:     docker-compose logs -f backend"
echo "   View Frontend:    docker-compose logs -f frontend"
echo "   Stop services:    docker-compose down"
echo "   Restart services: docker-compose restart"
echo ""
echo "Happy analyzing! 🎉"
