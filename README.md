# Options Straddle Dashboard

A real-time ATM (At-The-Money) Straddle charting application for NIFTY, BANKNIFTY, and SENSEX options. Built with React + FastAPI + TradingView Charts.

> **Note:** This app fetches live option-chain data via the Angel One SmartAPI and does not ship with a bundled offline/mock-data mode -- you need an Angel One trading account with API access enabled to run it against real data (see setup steps below). The small `paper_trades.json` files under `backtest_data/` and the `backtest_*` folders are illustrative sample output only, not live credentials or proprietary trading data.

**Developed by [Pawan Patidar](https://www.youtube.com/@SmartTradersIndia)**

[![YouTube - Smart Traders India](https://img.shields.io/badge/YouTube-Smart_Traders_India-red?style=flat&logo=youtube)](https://www.youtube.com/@SmartTradersIndia)
[![YouTube - AlgoExpert-OO7](https://img.shields.io/badge/YouTube-AlgoExpert--OO7-red?style=flat&logo=youtube)](https://www.youtube.com/@AlgoExpert-OO7)
[![Instagram](https://img.shields.io/badge/Instagram-@smart__traders__hub-E4405F?style=flat&logo=instagram)](https://www.instagram.com/smart_traders_hub/)

## Features

- 📊 **Multi-Chart Dashboard** - View NIFTY, BANKNIFTY, and SENSEX straddles simultaneously
- 🔄 **Real-Time Updates** - Auto-refresh every 3 seconds with live option prices
- 📈 **TradingView Charts** - Professional charting with candlestick, line, and area views
- 🎯 **Rolling ATM** - Automatically tracks the At-The-Money strike as underlying moves
- ⏱️ **Multiple Timeframes** - 1min, 3min, 5min, 15min, 30min, 1H, 1D
- 📉 **Underlying Overlay** - View spot price alongside straddle chart
- 🛠️ **Independent Controls** - Each chart has its own timeframe, expiry, and settings

---

## Prerequisites

Before you begin, make sure you have:

1. **Python 3.9+** - [Download Python](https://www.python.org/downloads/)
2. **Node.js 18+** - [Download Node.js](https://nodejs.org/)
3. **Angel One Account** - With API access enabled

---

## Step 1: Get Angel One API Credentials

You'll need 4 credentials from Angel One (formerly Angel Broking):

### 1.1 Create an Angel One Account
- Sign up at [Angel One](https://www.angelone.in/) if you don't have an account

### 1.2 Enable SmartAPI Access
1. Go to [SmartAPI Portal](https://smartapi.angelbroking.com/)
2. Login with your Angel One credentials
3. Click **"Create App"**
4. Fill in the details:
   - App Name: `StraddleChart` (any name)
   - Redirect URL: `https://localhost` (not used, but required)
5. After creating, you'll get your **API Key (Secret)**

### 1.3 Get Your TOTP Key
1. Download **Google Authenticator** or any TOTP app on your phone
2. In SmartAPI portal, go to **Profile** → **Enable TOTP**
3. Scan the QR code with your authenticator app
4. **Important**: Copy the **secret key** shown (looks like: `ABC123XYZ456...`)
   - This is your `ANGEL_TOTP_TOKEN`
   - You'll need this for automated login

### 1.4 Note Your Credentials
You should now have:
- **Client ID**: Your Angel One trading ID (e.g., `A12345678`)
- **Password**: Your trading password (NOT the PIN)
- **API Key**: From SmartAPI app creation
- **TOTP Secret**: The secret key (NOT the 6-digit code)

---

## Step 2: Download & Setup

### 2.1 Download the Application
```bash
# Clone or download this repository
cd /path/to/your/folder
```

### 2.2 Create Environment File
Create a file named `.env` in the project root folder:

```bash
# On Mac/Linux
touch .env

# On Windows (in Command Prompt)
echo. > .env
```

### 2.3 Add Your Credentials

This application supports **multiple API keys** for different purposes, each with separate rate limits:
- **Historical API**: For fetching candle data (getCandleData)
- **Trading API**: For order management (placeOrder, cancelOrder) - future use
- **Market API**: For live market data (ltpData, WebSocket)

Open `.env` in any text editor and add:

```env
# Account Credentials (shared across all APIs)
ANGEL_CLIENT_ID=your_client_id_here
ANGEL_PASSWORD=your_trading_password_here
ANGEL_TOTP_TOKEN=your_totp_secret_key_here

# Historical API (for fetching candle data)
HISTORICAL_API_KEY=your_historical_api_key
HISTORICAL_SECRET_KEY=your_historical_secret_key
HISTORICAL_ACCESS_TOKEN=
HISTORICAL_REFRESH_TOKEN=
HISTORICAL_FEED_TOKEN=

# Trading API (for order management - optional)
TRADING_API_KEY=your_trading_api_key
TRADING_SECRET_KEY=your_trading_secret_key
TRADING_ACCESS_TOKEN=
TRADING_REFRESH_TOKEN=
TRADING_FEED_TOKEN=

# Market API (for live data and WebSocket)
MARKET_API_KEY=your_market_api_key
MARKET_SECRET_KEY=your_market_secret_key
MARKET_ACCESS_TOKEN=
MARKET_REFRESH_TOKEN=
MARKET_FEED_TOKEN=
```

> 💡 **Tip**: Using separate API keys triples your rate limit capacity (3 req/sec × 3 = 9 req/sec total)!

> ⚠️ **Security Warning**: Never share your `.env` file or commit it to Git!

---

## Step 3: Run the Application

### 3.1 First Time Setup
The application will automatically install dependencies on first run.

```bash
# Mac/Linux
python3 start.py

# Windows
python start.py
```

### 3.2 What Happens on First Run
1. Creates a Python virtual environment
2. Installs Python dependencies (FastAPI, SmartAPI, etc.)
3. Installs frontend dependencies (npm install)
4. Starts the backend API server (port 8000)
5. Starts the frontend dev server (port 5173)
6. Opens your browser automatically

### 3.3 Daily Usage
After first setup, just run:
```bash
python3 start.py
```

The dashboard will open at: **http://localhost:5173**

---

## Step 4: Using the Dashboard

### Chart Controls
- **Timeframes**: Click 1m, 3m, 5m, etc. to change candle interval
- **Straddle Type**: Dropdown to switch between Candles/Line/Area
- **Underlying Type**: Toggle between Line/Candles for spot overlay
- **Expiry**: Select which expiry to view
- **Pause/Resume**: ⏸️ button to pause live updates
- **Zoom**: 🔍+/- buttons or mouse scroll

### Understanding the Chart
- **Yellow/Green Line**: Straddle price (CE + PE combined)
- **Orange Line**: Underlying index price (right Y-axis)
- **Day High/Low**: Horizontal dashed lines

---

## Troubleshooting

### "Failed to connect to backend"
- Make sure `start.py` is running
- Check if port 8000 is free: `lsof -i :8000`
- Restart the application

### "Authentication Failed" / "Invalid Credentials"
- Double-check your `.env` file credentials
- Ensure your TOTP key is the **secret key**, not the 6-digit code
- Verify your password is the trading password, not the PIN

### "No data for SENSEX"
- SENSEX data is available only during market hours (9:15 AM - 3:30 PM IST)
- Weekend/holidays will show no data

### Charts not loading
1. Clear browser cache
2. Restart `start.py`
3. Check terminal for error messages

### Port already in use
```bash
# Kill existing processes
kill -9 $(lsof -t -i:8000)  # Backend
kill -9 $(lsof -t -i:5173)  # Frontend
```

---

## API Rate Limits

Angel One has API rate limits:
- **3 requests/second** - Application handles this automatically
- **300 requests/hour** for historical data - Cached locally to minimize calls

If you see rate limit errors, wait a few minutes.

---

## File Structure

```
option_buying_signal_generator/
├── .env                    # Your credentials (create this!)
├── start.py                # Main launcher script
├── api_server.py           # FastAPI backend
├── straddle_data_fetcher.py # Option data logic
├── straddle_data_manager.py # Historical data & caching
├── instrument_dump.py      # Instrument master cache
├── cache/                  # Cached market data
└── frontend/               # React application
    ├── src/
    │   ├── App.jsx
    │   └── components/
    └── package.json
```

---

## Support & Contact

If you encounter issues or have feature requests:

1. Check the terminal output for error messages
2. Ensure market is open (9:15 AM - 3:30 PM IST, Mon-Fri)
3. Verify your Angel One account has API access enabled

**Connect with the Developer:**

📺 **YouTube**: [Smart Traders India](https://www.youtube.com/@SmartTradersIndia) | [AlgoExpert-OO7](https://www.youtube.com/@AlgoExpert-OO7)

📸 **Instagram**: [@smart_traders_hub](https://www.instagram.com/smart_traders_hub/)

---

## Credits

**Developer**: Pawan Patidar  
**Brand**: Smart Traders India  
**Contact**: Via YouTube or Instagram (links above)

---

## License

© 2024 Pawan Patidar / Smart Traders India. For personal use only. 

Trading involves risk. This software is provided "as is" without warranty. Use at your own risk.

---

**Happy Trading! 📈**

*Built with ❤️ by Pawan Patidar*
