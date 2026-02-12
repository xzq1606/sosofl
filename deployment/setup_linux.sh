#!/bin/bash
set -e

# Colors
GREEN='\033[0;32m'
NC='\033[0m' # No Color

echo -e "${GREEN}Starting setup for QuantSoSoFl on Linux...${NC}"

# Check for Python 3.10+
if ! command -v python3 &> /dev/null; then
    echo "Python 3 could not be found. Please install python3 first."
    exit 1
fi

# Create virtual environment
if [ ! -d ".venv" ]; then
    echo -e "${GREEN}Creating virtual environment...${NC}"
    python3 -m venv .venv
else
    echo "Virtual environment already exists."
fi

# Activate venv
source .venv/bin/activate

# Install requirements
if [ -f "requirements.txt" ]; then
    echo -e "${GREEN}Installing dependencies...${NC}"
    pip install --upgrade pip
    pip install -r requirements.txt
else
    echo "requirements.txt not found!"
    exit 1
fi

# Make scripts executable
chmod +x deployment/scripts/*.sh

echo -e "${GREEN}Setup complete!${NC}"
echo "To start the system, run: ./deployment/scripts/autorun_24x7.sh"
