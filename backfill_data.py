#!/usr/bin/env python3
"""
Historical Data Backfill Script
Fetches and stores 1 month of data for all instruments:
- Underlying (NIFTY, BANKNIFTY, SENSEX)
- Options/Straddle data (rolling ATM straddle)

Priority: Latest data first, then goes backwards.
Auto-cleanup: Deletes expired options data 1 week after expiry.
"""

import sys
import time
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent))

from angel_initialisation import initialize_angel, obj
from straddle_data_manager import StraddleDataManager
from options_utils import get_next_expiry

# Configuration
INSTRUMENTS = ['NIFTY', 'BANKNIFTY', 'SENSEX']
DAYS_TO_FETCH = 20  # Trading days to backfill for underlying
STRADDLE_DAYS = 20  # Trading days for straddle (one-time job, respect rate limits)
CLEANUP_AFTER_DAYS = 7  # Delete expired data after this many days
CACHE_DIR = Path('./cache/straddle_data')
API_DELAY = 1.0  # Seconds between API calls to respect rate limits


def get_trading_days(end_date: date, num_days: int) -> list:
    """Get list of trading days going backwards from end_date."""
    trading_days = []
    current = end_date
    
    while len(trading_days) < num_days:
        if current.weekday() < 5:  # Skip weekends
            trading_days.append(current)
        current = current - timedelta(days=1)
        
        if (end_date - current).days > 60:
            break
    
    return trading_days


def cleanup_expired_data():
    """Delete options data that expired more than 1 week ago."""
    print("\n🗑️ Cleaning up expired data...")
    
    today = date.today()
    cutoff = today - timedelta(days=CLEANUP_AFTER_DAYS)
    
    deleted_count = 0
    
    for cache_file in CACHE_DIR.glob("*.json"):
        try:
            # Parse expiry from filename (format: rolling_NIFTY_2025-12-09_5min_2025-12-08.json)
            parts = cache_file.stem.split('_')
            
            # Check for straddle/rolling data with expiry
            if 'rolling' in parts or len(parts) >= 4:
                # Try to find expiry date in filename
                for part in parts:
                    try:
                        expiry = datetime.strptime(part, '%Y-%m-%d').date()
                        # If expiry is more than 1 week ago, delete
                        if expiry < cutoff:
                            cache_file.unlink()
                            deleted_count += 1
                            print(f"  🗑️ Deleted: {cache_file.name} (expired: {expiry})")
                            break
                    except ValueError:
                        continue
                        
        except Exception as e:
            print(f"  ⚠ Error processing {cache_file.name}: {e}")
    
    print(f"  ✓ Cleaned up {deleted_count} expired files")
    return deleted_count


def backfill_underlying(manager: StraddleDataManager, symbol: str, days: int):
    """Backfill underlying data for a symbol."""
    print(f"\n{'='*50}")
    print(f"📊 {symbol} - Underlying Data ({days} days)")
    print(f"{'='*50}")
    
    today = date.today()
    trading_days = get_trading_days(today, days)
    
    total_candles = 0
    successful_days = 0
    
    for i, trading_date in enumerate(trading_days):
        try:
            df = manager.get_underlying_ohlc(symbol, '1min', trading_date)
            
            if df is not None and len(df) > 0:
                total_candles += len(df)
                successful_days += 1
                print(f"  [{i+1}/{len(trading_days)}] {trading_date}: ✓ {len(df)} candles")
            else:
                print(f"  [{i+1}/{len(trading_days)}] {trading_date}: ⚠ No data")
            
            time.sleep(0.3)  # Rate limiting
            
        except Exception as e:
            print(f"  [{i+1}/{len(trading_days)}] {trading_date}: ✗ {e}")
            time.sleep(1)
    
    return successful_days, total_candles


def backfill_straddle(manager: StraddleDataManager, symbol: str, expiry: date, days: int):
    """Backfill rolling straddle data for a symbol."""
    print(f"\n{'='*50}")
    print(f"📈 {symbol} - Rolling Straddle (Exp: {expiry}, {days} days)")
    print(f"{'='*50}")
    
    today = date.today()
    trading_days = get_trading_days(today, days)
    
    # Only fetch days before or equal to expiry
    trading_days = [d for d in trading_days if d <= expiry]
    
    total_candles = 0
    successful_days = 0
    
    for i, trading_date in enumerate(trading_days):
        try:
            # Use calculate_rolling_straddle for single day
            df = manager.calculate_rolling_straddle(symbol, expiry, '5min', trading_date, days=1)
            
            if df is not None and len(df) > 0:
                total_candles += len(df)
                successful_days += 1
                print(f"  [{i+1}/{len(trading_days)}] {trading_date}: ✓ {len(df)} candles")
            else:
                print(f"  [{i+1}/{len(trading_days)}] {trading_date}: ⚠ No data")
            
            time.sleep(API_DELAY)  # Respect API rate limits (one-time job)
            
        except Exception as e:
            print(f"  [{i+1}/{len(trading_days)}] {trading_date}: ✗ {e}")
            time.sleep(1)
    
    return successful_days, total_candles


def queue_straddle_backfill(manager: StraddleDataManager, symbol: str, days: int):
    """
    Async backfill: Queue tasks for Current and Next expiry.
    Leverages BackgroundFetchQueue for priority and rate limiting.
    """
    print(f"📊 {symbol}: Queueing background tasks for {days} days...")
    
    today = date.today()
    trading_days = get_trading_days(today, days)
    
    try:
        # Get Available Expiries
        expiries = manager.fetcher.instrument_master.get_available_expiries(symbol)
        
        # Determine Current and Next
        # Filter for upcoming expiries only
        upcoming = [e for e in expiries if e >= today]
        target_expiries = upcoming[:2] # Current and Next
        
        if not target_expiries:
            from options_utils import get_next_expiry
            target_expiries = [get_next_expiry(symbol)]
            
        print(f"  🎯 Targets: {[e.strftime('%Y-%m-%d') for e in target_expiries]}")
        
        count = 0
        for expiry in target_expiries:
            # Filter days relevant to expiry
            valid_days = [d for d in trading_days if d <= expiry]
            
            for trading_date in valid_days:
                # Add to queue (is_today logic handled inside add_task)
                is_today = (trading_date == today)
                manager.background_queue.add_task(symbol, expiry, trading_date, is_today=is_today)
                count += 1
                
        print(f"  ✓ Added {count} tasks to queue for {symbol}")
        
    except Exception as e:
        print(f"  ⚠ Error queueing for {symbol}: {e}")



def main():
    print("="*60)
    print("HISTORICAL DATA BACKFILL")
    print(f"Instruments: {', '.join(INSTRUMENTS)}")
    print(f"Days: {DAYS_TO_FETCH} | Cleanup after: {CLEANUP_AFTER_DAYS} days post-expiry")
    print("="*60)
    
    # Step 1: Cleanup expired data first
    cleanup_expired_data()
    
    # Step 2: Initialize Angel
    print("\n🔐 Connecting to Angel...")
    if not initialize_angel():
        print("❌ Failed to initialize")
        sys.exit(1)
    print("✓ Connected")
    
    manager = StraddleDataManager(obj)
    start_time = datetime.now()
    
    results = {
        'underlying': {},
        'straddle': {}
    }
    
    # Step 3: Backfill UNDERLYING for all instruments
    print("\n" + "="*60)
    print("PHASE 1: UNDERLYING DATA")
    print("="*60)
    
    for symbol in INSTRUMENTS:
        days, candles = backfill_underlying(manager, symbol, DAYS_TO_FETCH)
        results['underlying'][symbol] = {'days': days, 'candles': candles}
    
    # Step 4: Backfill STRADDLE for current expiry
    print("\n" + "="*60)
    print("PHASE 2: STRADDLE DATA (Current Expiry)")
    print("="*60)
    
    for symbol in INSTRUMENTS:
        try:
            expiry = get_next_expiry(symbol)
            # Full straddle backfill - one-time job, respect rate limits
            days, candles = backfill_straddle(manager, symbol, expiry, STRADDLE_DAYS)
            results['straddle'][symbol] = {'days': days, 'candles': candles, 'expiry': str(expiry)}
        except Exception as e:
            print(f"⚠ Error getting expiry for {symbol}: {e}")
            results['straddle'][symbol] = {'days': 0, 'candles': 0, 'error': str(e)}
    
    # Summary
    elapsed = datetime.now() - start_time
    
    print("\n" + "="*60)
    print("✅ BACKFILL COMPLETE")
    print("="*60)
    
    print("\nUnderlying:")
    for symbol, data in results['underlying'].items():
        print(f"  {symbol}: {data['days']} days, {data['candles']:,} candles")
    
    print("\nStraddle:")
    for symbol, data in results['straddle'].items():
        if 'error' not in data:
            print(f"  {symbol}: {data['days']} days, {data['candles']:,} candles (exp: {data['expiry']})")
        else:
            print(f"  {symbol}: ⚠ {data['error']}")
    
    print(f"\n⏱️ Time: {elapsed}")
    print(f"📁 Data: cache/straddle_data/")
    print("="*60)


if __name__ == "__main__":
    main()
