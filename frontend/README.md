# React + FastAPI Straddle Chart

Professional ATM Straddle Chart Dashboard with smooth, flicker-free updates.

## 🚀 One-Click Start

**Option 1: Shell Script (Mac/Linux)**
```bash
./start.sh
```

**Option 2: Python Script (Cross-platform)**
```bash
python start.py
```

The launcher will:
- ✅ Check and install all dependencies automatically
- ✅ Start both backend and frontend servers
- ✅ Open dashboard at http://localhost:5173

**First time setup**: Dependencies will be installed automatically (may take 1-2 minutes)

**Subsequent runs**: Starts instantly!

---

## Manual Setup (Alternative)

### 1. Install Backend Dependencies
```bash
pip install -r requirements_api.txt
```

### 2. Install Frontend Dependencies
```bash
cd frontend
npm install
```

### 3. Start Backend (Terminal 1)
```bash
python api_server.py
```

### 4. Start Frontend (Terminal 2)
```bash
cd frontend
npm run dev
```

## Features

✅ **Smooth, No-Flicker Updates** - Chart updates in place without redrawing  
✅ **TradingView Charts** - Professional candlestick visualization  
✅ **Real-time Data** - Auto-refresh every 3 seconds  
✅ **Pause/Resume** - Control updates during analysis  
✅ **Modern UI** - Beautiful dark theme with Tailwind CSS  
✅ **Overlay Charts** - Show underlying price on same chart  
✅ **Responsive** - Works on all screen sizes

## Architecture

- **Frontend**: React + Vite + TradingView Lightweight Charts + Tailwind CSS
- **Backend**: FastAPI + Python (reuses all existing logic)
- **Communication**: REST API with CORS support

## Development

Build for production:
```bash
cd frontend
npm run build
```

## Tech Stack

- React 18
- TradingView Lightweight Charts
- Tailwind CSS
- FastAPI
- Axios
