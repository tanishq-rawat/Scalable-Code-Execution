#!/bin/bash
# Build all executor Docker images for the sandbox
set -e

echo "Building executor images..."

docker build -t codeexec-python:latest ./docker/python/
echo "✓ codeexec-python:latest"

docker build -t codeexec-java:latest ./docker/java/
echo "✓ codeexec-java:latest"

docker build -t codeexec-cpp:latest ./docker/cpp/
echo "✓ codeexec-cpp:latest"

docker build -t codeexec-node:latest ./docker/node/
echo "✓ codeexec-node:latest"

echo ""
echo "All executor images built successfully!"
