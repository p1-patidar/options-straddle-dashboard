#!/bin/bash

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo "============================================================"
echo "  ATM STRADDLE CHART - ONE-CLICK LAUNCHER"
echo "============================================================"
echo ""

# Get the script directory
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$SCRIPT_DIR"

# Function to check if command exists
command_exists() {
    command -v "$1" >/dev/null 2>&1
}

# Check Python
if ! command_exists python && ! command_exists python3; then
    echo -e "${RED}❌ Python not found. Please install Python 3.8+${NC}"
    exit 1
fi

PYTHON_CMD=$(command_exists python3 && echo "python3" || echo "python")

# Check Node.js
if ! command_exists npm; then
    echo -e "${RED}❌ Node.js/npm not found. Please install Node.js${NC}"
    exit 1
fi

# Check/Install Python dependencies
echo -e "${BLUE}📦 Checking Python dependencies...${NC}"
if [ ! -d ".venv" ]; then
    echo -e "${YELLOW}Creating virtual environment...${NC}"
    $PYTHON_CMD -m venv .venv
fi

source .venv/bin/activate

if ! pip show fastapi >/dev/null 2>&1; then
    echo -e "${YELLOW}Installing Python dependencies...${NC}"
    pip install -r requirements_api.txt
else
    echo -e "${GREEN}✓ Python dependencies installed${NC}"
fi

# Check/Install Node dependencies
echo -e "${BLUE}📦 Checking Node.js dependencies...${NC}"
cd frontend
if [ ! -d "node_modules" ]; then
    echo -e "${YELLOW}Installing Node.js dependencies (this may take a minute)...${NC}"
    npm install
else
    echo -e "${GREEN}✓ Node.js dependencies installed${NC}"
fi
cd ..

echo ""
echo -e "${GREEN}✅ All dependencies ready!${NC}"
echo ""
echo "============================================================"
echo "  STARTING SERVERS"
echo "============================================================"
echo ""
echo -e "${BLUE}🚀 Starting FastAPI backend on http://localhost:8000${NC}"
echo -e "${BLUE}🚀 Starting React frontend on http://localhost:5173${NC}"
echo ""
echo "Press Ctrl+C to stop both servers"
echo ""

# Function to cleanup on exit
cleanup() {
    echo ""
    echo -e "${YELLOW}Shutting down servers...${NC}"
    kill $(jobs -p) 2>/dev/null
    exit 0
}

trap cleanup INT TERM

# Start backend in background
$PYTHON_CMD api_server.py &
BACKEND_PID=$!

# Wait a bit for backend to start
sleep 2

# Start frontend in background
cd frontend
npm run dev &
FRONTEND_PID=$!

# Wait for both processes
wait $BACKEND_PID $FRONTEND_PID
