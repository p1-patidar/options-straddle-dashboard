
import os
import glob

log_dir = r"c:\Users\patid\Desktop\smart_api_app\logs\2025-12-11"
list_of_files = glob.glob(os.path.join(log_dir, "*.log"))
if list_of_files:
    latest_file = max(list_of_files, key=os.path.getctime)
    with open(latest_file, 'r', encoding='utf-8', errors='ignore') as f:
        lines = f.readlines()
        for line in lines[-50:]:
            print(line.strip())
else:
    print("No log files found")
