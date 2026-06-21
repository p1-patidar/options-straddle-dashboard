#!/usr/bin/env python3
"""
Quick Start Script for SuperTrend Signal Generator
Demonstrates basic usage with helpful comments
"""

import subprocess
import sys
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

def check_requirements():
    """Check if all required environment variables are set"""
    required_vars = [
        "ANGEL_KEY_SECRET",
        "ANGEL_SECRET_KEY",
        "ANGEL_CLIENT_ID",
        "ANGEL_PASSWORD",
        "ANGEL_TOTP_TOKEN"
    ]
    
    missing = []
    for var in required_vars:
        if not os.getenv(var):
            missing.append(var)
    
    if missing:
        print("❌ Missing required environment variables:")
        for var in missing:
            print(f"   - {var}")
        print("\nPlease add these to your .env file")
        return False
    
    print("✅ All required environment variables are set")
    return True

def main():
    """Main entry point"""
    print("=" * 60)
    print("SuperTrend Signal Generator - Quick Start")
    print("=" * 60)
    print()
    
    # Check requirements
    if not check_requirements():
        sys.exit(1)
    
    print("\n📊 Starting signal generator with default settings:")
    print("   • Symbol: NIFTY50")
    print("   • Timeframe: 5 minutes")
    print("   • ATR Period: 10")
    print("   • Multiplier: 3")
    print()
    print("💡 Tip: Press Ctrl+C to stop\n")
    print("=" * 60)
    print()
    
    # Run the signal generator
    try:
        subprocess.run([
            sys.executable,
            "supertrend_signal_generator.py"
        ])
    except KeyboardInterrupt:
        print("\n\n👋 Signal generator stopped")
    except Exception as e:
        print(f"\n❌ Error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
