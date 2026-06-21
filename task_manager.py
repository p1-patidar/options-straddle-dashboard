"""
Task Manager
============
Centralized worker pool management for specialized task execution.
Implements the "Departmental" architecture:
- API Workers: Limited concurrency (3) for external API/Network tasks.
- CPU Workers: CPU-bound tasks (Pandas, Math).
- IO Workers: File System/Cache tasks.
"""
from concurrent.futures import ThreadPoolExecutor
import os
import atexit

class TaskManager:
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(TaskManager, cls).__new__(cls)
            cls._instance._init_pools()
        return cls._instance
    
    def _init_pools(self):
        print("🔧 Initializing TaskManager Worker Pools...")
        
        # 1. API Pool: Strictly limited for Angel API to prevent timeouts
        # Lower limits = Higher reliability for external APIs
        self.api_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="API_Worker")
        
        # 3. Compute Pool: For CPU intensive tasks (Pandas resampling, straddle calc)
        # Uses 60% of logical cores to leave room for System/UI
        total_cores = os.cpu_count() or 4
        cpu_workers = max(2, int(total_cores * 0.6)) # Min 2, Target 60%
        self.compute_pool = ThreadPoolExecutor(max_workers=cpu_workers, thread_name_prefix="CPU_Worker")
        
        # 3. IO Pool: For local File I/O (Cache read/write)
        # IO is fast but blocking, can have modest concurrency
        self.io_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="IO_Worker")
        
        print(f"  ✓ API Pool: 3 workers")
        print(f"  ✓ CPU Pool: {total_cores} cores ({cpu_workers} workers)")
        print(f"  ✓ IO Pool: 4 workers")

        # Register shutdown
        atexit.register(self.shutdown)
        
    def get_api_pool(self):
        return self.api_pool
        
    def get_compute_pool(self):
        return self.compute_pool
        
    def get_io_pool(self):
        return self.io_pool

    def shutdown(self):
        print("🛑 Shutting down TaskManager pools...")
        self.api_pool.shutdown(wait=False)
        self.compute_pool.shutdown(wait=False)
        self.io_pool.shutdown(wait=False)

# Global Accessor
task_manager = TaskManager()
