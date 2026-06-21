"""
Launcher for ATM Straddle Chart Application
Initializes Angel Broking authentication and starts Dash server
"""

import os
import sys
import webbrowser
from threading import Timer

from angel_initialisation import initialize_angel, obj
from straddle_chart_app import app, init_data_fetcher


def open_browser():
    """Open browser after short delay"""
    webbrowser.open_new('http://127.0.0.1:8050/')


def main():
    """Main entry point"""
    print("=" * 60)
    print("  ATM STRADDLE CANDLESTICK CHART APPLICATION")
    print("=" * 60)
    print()
    
    # Step 1: Initialize Angel Broking
    print("🔐 Initializing Angel Broking authentication...")
    if not initialize_angel():
        print("❌ Failed to initialize Angel Broking API")
        print("Please check your credentials in .env file")
        sys.exit(1)
    
    print("✅ Angel Broking authentication successful")
    print()
    
    # Step 2: Initialize data fetcher
    print("📊 Initializing data fetcher...")
    init_data_fetcher(obj)
    print("✅ Data fetcher ready")
    print()
    
    # Step 3: Start Dash server
    print("🚀 Starting Dash server...")
    print()
    print("=" * 60)
    print("  APPLICATION READY!")
    print("=" * 60)
    print()
    print("📱 Access the application at: http://127.0.0.1:8050/")
    print()
    print("Features:")
    print("  • Real-time ATM straddle candlestick charts")
    print("  • Multiple instruments: Nifty, BankNifty, Sensex")
    print("  • Chart types: Candlestick, Line, OHLC, Area")
    print("  • Timeframes: 1min to 1day")
    print("  • Overlay underlying price charts")
    print()
    print("Press Ctrl+C to stop the server")
    print("=" * 60)
    print()
    
    # Open browser after 1.5 seconds
    Timer(1.5, open_browser).start()
    
    # Run the app
    app.run(debug=False, host='127.0.0.1', port=8050)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n👋 Shutting down gracefully...")
        print("Thank you for using ATM Straddle Chart Application!")
        sys.exit(0)
