
import pandas as pd
from datetime import date
import sys
import os

# Set up path so we can import modules
sys.path.append(os.getcwd())

# MOCK SmartApi module to bypass import error
from unittest.mock import MagicMock
sys.modules['SmartApi'] = MagicMock()
sys.modules['SmartApi.smartConnect'] = MagicMock()
# Also mock the class inside it
mock_api = MagicMock()
sys.modules['SmartApi.smartConnect'].SmartConnect = mock_api

# Mock dependencies to avoid full server startup
from straddle_data_manager import StraddleDataManager
from straddle_data_fetcher import StraddleDataFetcher, RateLimiter
# Patch RateLimiter to avoid threading issues in script
RateLimiter.__init__ = lambda self, requests_per_second=1: None
RateLimiter.wait = lambda self: None

def test_resample_logic():
    print("--- Testing _resample_data Logic ---")
    
    manager = StraddleDataManager(smart_api=None)
    
    # Create dummy 1-min data (9 minutes = 3 x 3min candles)
    dates = pd.date_range(start='2025-01-01 09:15:00', periods=9, freq='1min')
    data = []
    for match, ts in enumerate(dates):
        data.append({
            'timestamp': ts,
            'open': 100, 'high': 105, 'low': 95, 'close': 102, 'volume': 1000,
            'spot': 25000 + match  # Spot increases 25000, 25001, ...
        })
    
    df_1min = pd.DataFrame(data)
    print("Input 1min DataFrame:")
    print(df_1min[['timestamp', 'spot']].head())
    
    # Resample to 3min
    print("\nResampling to 3min...")
    resampled = manager._resample_data(df_1min, '3min')
    
    print("\nResult DataFrame:")
    print(resampled)
    
    if 'spot' in resampled.columns:
        print(f"\n✅ 'spot' column FOUND in resampled data!")
        print("Values:", resampled['spot'].tolist())
        # Check correctness: 3min uses LAST value of the bucket
        # Bucket 1 (09:15, 16, 17) -> spot should be 25002
        first_spot = resampled.iloc[0]['spot']
        if first_spot == 25002:
             print("✅ Spot aggregation (last) is CORRECT")
        else:
             print(f"❌ Spot aggregation INCORRECT (Expected 25002, Got {first_spot})")
    else:
        print("\n❌ 'spot' column MISSING (Fix Failed)!")

if __name__ == "__main__":
    test_resample_logic()
