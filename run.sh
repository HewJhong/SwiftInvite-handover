#!/bin/bash

# SwiftInvite Startup Script
# This script helps you quickly start the application

echo "🚀 Starting SwiftInvite..."
echo ""

# Check if virtual environment exists
if [ ! -d "venv" ]; then
    echo "📦 Virtual environment not found. Creating one..."
    python3 -m venv venv
    echo "✅ Virtual environment created!"
    echo ""
fi

# Activate virtual environment
echo "🔄 Activating virtual environment..."
source venv/bin/activate

# Install/update dependencies
echo "📥 Installing dependencies..."
pip install -q --upgrade pip
pip install -q -r requirements.txt
echo "✅ Dependencies installed!"
echo ""

# Start the server
echo "🌐 Starting FastAPI server..."
echo "   Access the app at: http://localhost:8000"
echo "   Press Ctrl+C to stop the server"
echo ""

python main.py
