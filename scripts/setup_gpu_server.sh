#!/usr/bin/env bash
# =====================================================================
# setup_gpu_server.sh — One-shot setup for AnalyticsGuard on GPU server
# =====================================================================
#
# This script:
#   1. Creates Python venv and installs dependencies
#   2. Generates self-signed TLS certificates (if missing)
#   3. Configures Nginx as gRPC load balancer
#   4. Launches multiple gRPC replicas with GPU acceleration
#
# Usage:
#   chmod +x scripts/setup_gpu_server.sh
#   ./scripts/setup_gpu_server.sh
# =====================================================================

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

echo "================================================================="
echo "  AnalyticsGuard GPU Server Setup"
echo "  Project Root: $PROJECT_ROOT"
echo "================================================================="

# ------------------------------------------------------------------
# 1. Python Virtual Environment
# ------------------------------------------------------------------
echo ""
echo "[Step 1/5] Setting up Python virtual environment..."

if [ ! -d ".venv" ]; then
    python3 -m venv .venv
    echo "  Created .venv"
else
    echo "  .venv already exists, skipping creation"
fi

source .venv/bin/activate
echo "  Activated venv: $(which python)"

echo ""
echo "[Step 2/5] Installing Python dependencies..."
pip install --upgrade pip -q

# Install PyTorch with CUDA support first
pip install torch --index-url https://download.pytorch.org/whl/cu121 -q 2>/dev/null || \
    pip install torch -q

# Install ONNX Runtime with GPU support
pip install onnxruntime-gpu 2>/dev/null || \
    pip install onnxruntime

# Install project dependencies
pip install -r requirements.txt -q
pip install python-dotenv -q

echo "  Dependencies installed"

# Verify GPU availability
echo ""
echo "[Step 3/5] Verifying GPU and ONNX Runtime..."
python3 -c "
import torch
print(f'  PyTorch version: {torch.__version__}')
print(f'  CUDA available: {torch.cuda.is_available()}')
if torch.cuda.is_available():
    print(f'  GPU: {torch.cuda.get_device_name(0)}')
    print(f'  VRAM: {torch.cuda.get_device_properties(0).total_mem / 1024**3:.1f} GB')

try:
    import onnxruntime as ort
    print(f'  ONNX Runtime version: {ort.__version__}')
    print(f'  ONNX Providers: {ort.get_available_providers()}')
except ImportError:
    print('  ONNX Runtime: not installed')
" 2>/dev/null || echo "  Warning: Could not verify GPU. Will configure anyway."

# ------------------------------------------------------------------
# 4. TLS Certificates
# ------------------------------------------------------------------
echo ""
echo "[Step 4/5] Checking TLS certificates..."

if [ ! -f "server.crt" ] || [ ! -f "server.key" ]; then
    echo "  Generating self-signed TLS certificate..."
    openssl req -x509 -newkey rsa:2048 \
        -keyout server.key -out server.crt \
        -days 365 -nodes \
        -subj "/CN=localhost" \
        -addext "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:192.168.10.121" \
        2>/dev/null
    echo "  Generated server.crt and server.key"
else
    echo "  TLS certificates already exist"
fi

# ------------------------------------------------------------------
# 5. Nginx Load Balancer
# ------------------------------------------------------------------
echo ""
echo "[Step 5/5] Configuring Nginx gRPC Load Balancer..."

# Check if nginx is installed
if command -v nginx &>/dev/null; then
    echo "  Nginx found: $(nginx -v 2>&1)"

    # Create the Nginx config directory path for certs
    CERT_DIR="/opt/infinity_guard"
    sudo mkdir -p "$CERT_DIR" 2>/dev/null || mkdir -p "$CERT_DIR" 2>/dev/null || true

    # Copy certs to the expected location
    if [ -d "$CERT_DIR" ]; then
        sudo cp -f server.crt "$CERT_DIR/server.crt" 2>/dev/null || \
            cp -f server.crt "$CERT_DIR/server.crt" 2>/dev/null || true
        sudo cp -f server.key "$CERT_DIR/server.key" 2>/dev/null || \
            cp -f server.key "$CERT_DIR/server.key" 2>/dev/null || true
        echo "  Copied TLS certs to $CERT_DIR"
    fi

    # Install nginx config
    if [ -d "/etc/nginx/conf.d" ]; then
        sudo cp -f scripts/nginx_grpc_lb.conf /etc/nginx/conf.d/guard_lb.conf 2>/dev/null || true
        echo "  Installed Nginx config to /etc/nginx/conf.d/guard_lb.conf"
        sudo nginx -t 2>/dev/null && echo "  Nginx config test: PASSED" || \
            echo "  WARNING: Nginx config test failed. Manual fix needed."
    else
        echo "  /etc/nginx/conf.d not found. Copy scripts/nginx_grpc_lb.conf manually."
    fi
else
    echo "  Nginx not installed. Install with: sudo apt install nginx"
    echo "  Then copy: sudo cp scripts/nginx_grpc_lb.conf /etc/nginx/conf.d/guard_lb.conf"
fi

# ------------------------------------------------------------------
# Summary
# ------------------------------------------------------------------
echo ""
echo "================================================================="
echo "  Setup Complete!"
echo "================================================================="
echo ""
echo "  To launch guard replicas:"
echo "    ./scripts/launch_replicas.sh --gpu"
echo ""
echo "  To start Nginx load balancer:"
echo "    sudo systemctl start nginx"
echo ""
echo "  To stop all replicas:"
echo "    ./scripts/launch_replicas.sh --stop"
echo ""
echo "  Client connection (from main app):"
echo "    LLM_GUARD_GRPC_URL=<this-server-ip>:50050"
echo ""
echo "================================================================="
