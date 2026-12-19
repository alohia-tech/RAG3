#!/bin/bash

echo "Starting RAG3 Frontend and Backend..."
echo ""

# Kill any existing processes
echo "Cleaning up old processes..."
taskkill /IM node.exe /F 2>/dev/null
taskkill /IM python.exe /F 2>/dev/null
sleep 2

# Start Backend
echo "Starting Backend on port 8000..."
cd c:/Users/dell/OneDrive/Desktop/RAG3/backend
source venv/Scripts/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!
echo "Backend started (PID: $BACKEND_PID)"
sleep 3

# Start Frontend
echo "Starting Frontend on port 5173..."
cd c:/Users/dell/OneDrive/Desktop/RAG3/frontend
npm run dev &
FRONTEND_PID=$!
echo "Frontend started (PID: $FRONTEND_PID)"
sleep 3

echo ""
echo "========================================"
echo "RAG3 Services Running:"
echo "========================================"
echo "Frontend: http://localhost:5173"
echo "Backend:  http://localhost:8000"
echo "API:      http://localhost:8000/api"
echo "Docs:     http://localhost:8000/docs"
echo ""
echo "Press Ctrl+C to stop all services"
echo "========================================"
