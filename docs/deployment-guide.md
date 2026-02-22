# Deployment Guide

This guide covers deploying the Modular BirdNET System in various environments.

## Deployment Options

1. **Docker Compose** - Single-host deployment (recommended for small installations)
2. **Kubernetes** - Distributed deployment with orchestration
3. **Manual** - Direct installation on host systems

## Docker Compose Deployment

Docker Compose is the easiest way to deploy all services on a single host.

### Prerequisites

- Docker Engine 20.10+
- Docker Compose 2.0+

### Steps

1. Clone the repository
2. Copy and edit configuration files
3. Run `docker-compose up -d`

Detailed instructions coming soon.

## Kubernetes Deployment

For production deployments requiring high availability and scalability.

### Prerequisites

- Kubernetes cluster 1.24+
- kubectl configured
- Persistent storage provisioner

### Steps

Kubernetes manifests will be provided in the `deploy/kubernetes/` directory.

## Raspberry Pi Deployment

Special considerations for deploying listener services on Raspberry Pi devices.

### Prerequisites

- Raspberry Pi 3B+ or newer
- Raspberry Pi OS (64-bit)
- USB microphone

Detailed instructions coming soon.
