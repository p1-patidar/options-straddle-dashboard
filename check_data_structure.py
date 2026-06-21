import json
import glob
import os

data_dir = r"c:\Users\patid\Desktop\smart_api_app\cache\straddle_data"

# Find latest NIFTY Underlying
u_files = glob.glob(os.path.join(data_dir, "underlying_NIFTY_1min_*.json"))
u_files.sort(key=os.path.getmtime, reverse=True)

if u_files:
    print(f"Checking Underlying: {u_files[0]}")
    with open(u_files[0], 'r') as f:
        data = json.load(f)
        print(f"Type: {type(data)}")
        if isinstance(data, list):
            print(f"Len: {len(data)}")
            if len(data) > 0: print("Sample:", data[0])
        elif isinstance(data, dict):
            print(f"Keys: {data.keys()}")
            # Check for data key
            if 'data' in data:
                print(f"Data Len: {len(data['data'])}")
                if len(data['data']) > 0: print("Sample:", data['data'][0])

# Find latest NIFTY Straddle
s_files = glob.glob(os.path.join(data_dir, "rolling_NIFTY_*_1min_*.json"))
s_files.sort(key=os.path.getmtime, reverse=True)

if s_files:
    print(f"Checking Straddle: {s_files[0]}")
    with open(s_files[0], 'r') as f:
        data = json.load(f)
        print(f"Type: {type(data)}")
        if isinstance(data, list):
            print(f"Len: {len(data)}")
            if len(data) > 0: print("Sample:", data[0])
        elif isinstance(data, dict):
            print(f"Keys: {data.keys()}")
            if 'data' in data:
                print(f"Data List Len: {len(data['data'])}")
                if len(data['data']) > 0: print("Sample:", data['data'][0])
