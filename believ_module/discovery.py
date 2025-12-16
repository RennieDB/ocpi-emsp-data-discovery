"""
Believ chargepoint discovery with comprehensive request tracking.
"""
import requests
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
from believ_module.request_logger import RequestLogger

class BelievDiscovery:
    """
    Intelligent discovery and caching system for Believ chargepoints.
    
    Key Features:
    - Intelligent Gap Detection: Skips ahead after N consecutive misses
    - Persistent Cache: Stores discovered labels and full data
    - Resumable Discovery: Can resume from last checked number
    - Rate Limiting: Built-in 1 second delay between requests    - Token Management: Automatically refreshes OAuth2 tokens
    - Error Handling: Handles 404, 429, 503 responses appropriately
    - Progress Tracking: Saves progress periodically
    """
    
    BASE_URL = "https://api.believ.com"
    CACHE_DIR = Path("cache/believ")
    KNOWN_LOCATIONS_FILE = CACHE_DIR / "known_locations.json"
    DATA_CACHE_DIR = CACHE_DIR / "chargepoint_data"
    PROGRESS_FILE = CACHE_DIR / "discovery_progress.json"
    
    def __init__(self, client_id: str, client_secret: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.token = None
        self.token_expires = 0
        self._ensure_cache_dirs()
        self.logger = RequestLogger(self.CACHE_DIR)
        
    def _ensure_cache_dirs(self):
        """Create cache directories if they don't exist."""
        self.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        self.DATA_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        
    # ===== TOKEN MANAGEMENT =====
    def _get_token(self) -> str:
        """
        Obtain OAuth2 bearer token using client credentials.
        Automatically refreshes when expired.
        """
        if self.token and time.time() < self.token_expires:
            return self.token
            
        print("🔑 Obtaining new OAuth2 token...")
        
        try:
            response = requests.post(
                f"{self.BASE_URL}/oauth/token",
                headers={"Accept": "application/json"},
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret
                },
                timeout=10
            )
            response.raise_for_status()
            
            data = response.json()
            self.token = data["access_token"]
            # Assume token valid for 1 hour if not specified, refresh 1 min early
            self.token_expires = time.time() + data.get("expires_in", 3600) - 60
            
            print("✓ Token obtained successfully")
            return self.token
            
        except requests.exceptions.RequestException as e:
            print(f"❌ Failed to obtain token: {e}")
            raise
      # ===== ERROR HANDLING & RATE LIMITING =====
    def _fetch_evse(self, label: str, retry_count: int = 0, max_429_retries: int = 2) -> Optional[Dict]:
        """
        Fetch EVSE data for a given label with comprehensive error handling and logging.
        
        Handles:
        - 200: Success (logs and returns data)
        - 404: Not found (logs as definitive)
        - 429: Rate limited (retries up to max_429_retries with backoff)
        - 503: Service unavailable (logs, may indicate private charger)
        - Token expiry (auto-refreshes)
        
        Args:
            label: Chargepoint label (e.g., A0123)
            retry_count: Current retry attempt for 429
            max_429_retries: Maximum retries for 429 (default: 2)
            
        Returns:
            Dict with chargepoint data if found, None otherwise
        """
        token = self._get_token()
        
        try:
            response = requests.get(
                f"{self.BASE_URL}/1.0/evses/{label}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json"
                },
                timeout=10
            )
            
            if response.status_code == 200:
                data = response.json()
                location_name = data['location']['name']
                location_id = data['location']['id']
                
                # Log success
                self.logger.log_request(
                    label=label,
                    status_code=200,
                    message=f"Found - {location_name}",
                    location_id=location_id,
                    retry_count=retry_count
                )
                
                return data
                
            elif response.status_code == 404:
                # Definitive - doesn't exist
                self.logger.log_request(
                    label=label,
                    status_code=404,
                    message="Not found - confirmed empty",
                    retry_count=retry_count
                )
                return None
                
            elif response.status_code == 401:
                # Token expired, refresh and retry once
                if retry_count == 0:
                    timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    print(f"[{timestamp}] 🔄 Token expired, refreshing...")
                    self.token = None  # Force refresh
                    return self._fetch_evse(label, retry_count + 1, max_429_retries)
                else:
                    timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    self.logger.log_request(
                        label=label,
                        status_code=401,
                        message="Authentication failed",
                        retry_count=retry_count
                    )
                    raise Exception(f"[{timestamp}] Authentication failed after token refresh")
                    
            elif response.status_code == 429:
                # Rate limited - retry with exponential backoff
                if retry_count < max_429_retries:
                    backoff = 2 * (2 ** retry_count)  # 2s, 4s
                    timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    print(f"[{timestamp}] ⏸️  Rate limited (429), retry {retry_count + 1}/{max_429_retries}, waiting {backoff}s...")
                    time.sleep(backoff)
                    retry_timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    print(f"[{retry_timestamp}] 🔄 Retrying {label} after {backoff}s backoff...")
                    return self._fetch_evse(label, retry_count + 1, max_429_retries)
                else:
                    # Max retries exceeded
                    timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    print(f"[{timestamp}] ❌ Max retries exceeded for {label}")
                    self.logger.log_request(
                        label=label,
                        status_code=429,
                        message="Rate limited - max retries exceeded",
                        retry_count=retry_count
                    )
                    return None
                    
            elif response.status_code == 503:
                # Service unavailable - may indicate private charger
                timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                self.logger.log_request(
                    label=label,
                    status_code=503,
                    message="Service unavailable",
                    retry_count=retry_count
                )
                print(f"[{timestamp}] ⚠️  Service unavailable (503) for {label}")
                return None
                
            else:
                # Other error
                self.logger.log_request(
                    label=label,
                    status_code=response.status_code,
                    message=f"HTTP {response.status_code}",
                    retry_count=retry_count
                )
                response.raise_for_status()
                
        except requests.exceptions.Timeout:
            timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            print(f"[{timestamp}] ⏱️  Timeout fetching {label}")
            self.logger.log_request(
                label=label,
                status_code=0,
                message="Timeout",
                retry_count=retry_count
            )
            return None
            
        except requests.exceptions.RequestException as e:
            timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            print(f"[{timestamp}] ❌ Error fetching {label}: {e}")
            self.logger.log_request(
                label=label,
                status_code=0,
                message=f"Request exception: {str(e)}",
                retry_count=retry_count
            )
            raise
    
    # ===== PERSISTENT CACHE =====
    def _load_known_locations(self) -> Dict:
        """Load the cache of known locations."""
        if self.KNOWN_LOCATIONS_FILE.exists():
            with open(self.KNOWN_LOCATIONS_FILE, 'r') as f:
                return json.load(f)
        return {
            "labels": [],
            "last_updated": None,
            "last_checked_number": 0,
            "total_discovered": 0,
            "discovery_ranges": []
        }
        
    def _save_known_locations(self, data: Dict):
        """Save the cache of known locations."""
        data["last_updated"] = datetime.now().isoformat()
        with open(self.KNOWN_LOCATIONS_FILE, 'w') as f:
            json.dump(data, f, indent=2)
            
    def _save_chargepoint_data(self, label: str, data: Dict):
        """Save individual chargepoint data to cache."""
        cache_file = self.DATA_CACHE_DIR / f"{label}.json"
        data["cached_at"] = datetime.now().isoformat()
        data["label"] = label
        with open(cache_file, 'w') as f:
            json.dump(data, f, indent=2)
    
    # ===== PROGRESS TRACKING =====
    def _load_progress(self) -> Dict:
        """Load discovery progress for resumability."""
        if self.PROGRESS_FILE.exists():
            with open(self.PROGRESS_FILE, 'r') as f:
                return json.load(f)
        return {
            "current_number": 0,
            "consecutive_misses": 0,
            "current_range_start": 0,
            "discovered_in_session": [],
            "last_save": None
        }
    
    def _save_progress(self, progress: Dict):
        """Save discovery progress."""
        progress["last_save"] = datetime.now().isoformat()
        with open(self.PROGRESS_FILE, 'w') as f:
            json.dump(progress, f, indent=2)
    
    def _clear_progress(self):
        """Clear progress file after successful completion."""
        if self.PROGRESS_FILE.exists():
            self.PROGRESS_FILE.unlink()
      # ===== SEQUENTIAL DISCOVERY (CONSERVATIVE) =====
    def discover_range(self, start: int = 1, end: int = 3999, 
                       resume: bool = True) -> List[str]:
        """
        Sequentially discover chargepoints in a range (conservative approach).
        Checks every label without skipping to ensure no chargepoints are missed.
        
        Features:
        - No skipping - checks every label sequentially
        - Resumable (can continue from interruption)
        - Progress tracking (saves every 10 checks)
        - Minimal delay between requests (1.0 sec for rate limit compliance)
        
        Args:
            start: Starting number (default 1)
            end: Ending number (default 3999)
            resume: Resume from last saved progress (default True)
            
        Returns:
            List of discovered labels
        """
        known_data = self._load_known_locations()
        discovered = []
        consecutive_misses = 0
        
        # Load progress for resumability
        if resume:
            progress = self._load_progress()
            if progress["current_number"] > start:
                start = progress["current_number"]
                print(f"📂 Resuming from A{start:04d}")
        else:
            progress = self._load_progress()
        
        total_range = end - start + 1
        print(f"🔍 Sequential discovery: A{start:04d} to A{end:04d}")
        print(f"📏 Total labels to check: {total_range}")
        print(f"⏱️  Estimated time: ~{total_range} seconds ({total_range/60:.1f} minutes)")
        print(f"⚡ Rate limit: 1.0 second per request (API requirement)\n")
        
        num = start
        while num <= end:
            label = f"A{num:04d}"
              # Rate limiting: 1 request per second (API requirement)
            time.sleep(1.0)
            
            print(f"Checking {label}...", end=" ", flush=True)
            data = self._fetch_evse(label)
            
            if data:
                # Found chargepoint
                location_name = data['location']['name']
                print(f"✓ Found - {location_name}")
                discovered.append(label)
                consecutive_misses = 0
                
                # Save to cache
                if label not in known_data["labels"]:
                    known_data["labels"].append(label)
                    known_data["total_discovered"] = len(known_data["labels"])
                self._save_chargepoint_data(label, data)
                
            else:
                # Check what kind of "not found" this was
                log_entry = self.logger._load_request_log().get(label, {})
                latest_status = log_entry.get("latest_status")
                
                if latest_status == 404:
                    print("✗ Not found (404)")
                elif latest_status == 503:
                    total_503s = log_entry.get("total_503s", 1)
                    if total_503s >= 2:
                        print(f"⚠️  Service unavailable (503) [x{total_503s} - possible private charger]")
                    else:
                        print(f"⚠️  Service unavailable (503) [will retry]")
                elif latest_status == 0:
                    print("⏱️  Timeout")
                else:
                    print(f"✗ Error ({latest_status})")
                
                consecutive_misses += 1
            
            num += 1
            
            # Progress tracking: Save every 10 checks
            if num % 10 == 0:
                progress["current_number"] = num
                progress["consecutive_misses"] = consecutive_misses
                progress["discovered_in_session"] = discovered
                self._save_progress(progress)
                
                known_data["last_checked_number"] = num
                self._save_known_locations(known_data)
                
                # Progress indicator with ETA
                percent = ((num - start) / total_range) * 100
                remaining = end - num
                eta_minutes = remaining / 60
                print(f"  📊 Progress: {percent:.1f}% ({len(discovered)} found, ~{eta_minutes:.1f} min remaining)")
        
        # Final save
        known_data["last_checked_number"] = end
        known_data["discovery_ranges"].append({
            "start": start,
            "end": end,
            "discovered": len(discovered),
            "completed_at": datetime.now().isoformat()        })
        self._save_known_locations(known_data)
        self._clear_progress()
        
        print(f"\n✅ Discovery complete!")
        print(f"   Found: {len(discovered)} new chargepoints")
        print(f"   Total known: {len(known_data['labels'])} chargepoints")
        
        # Show retry recommendations
        retry_queue = self.logger.get_retry_queue()
        if retry_queue:
            print(f"\n⚠️  {len(retry_queue)} labels need retry (503/timeout)")
            print(f"   Run: python -m believ_module retry")
        
        return discovered
    
    # ===== RETRY UNCERTAIN RESULTS =====
    def retry_uncertain(self, status_filter: Optional[int] = None) -> Dict[str, int]:
        """
        Retry labels that got uncertain results (503, timeout).
        
        Args:
            status_filter: Only retry specific status (e.g., 503), or None for all uncertain
            
        Returns:
            Dict with counts of outcomes
        """
        retry_queue = self.logger.get_retry_queue()
        
        if status_filter:
            retry_queue = [item for item in retry_queue if item["status"] == status_filter]
        
        if not retry_queue:
            print("No labels need retry!")
            return {"total": 0}
        
        print(f"🔄 Retrying {len(retry_queue)} uncertain labels...")
        print(f"⏱️  Estimated time: ~{len(retry_queue)} seconds\n")
        
        results = {
            "total": len(retry_queue),
            "found": 0,
            "confirmed_empty": 0,
            "still_503": 0,
            "still_timeout": 0
        }
        
        for idx, item in enumerate(retry_queue, 1):
            label = item["label"]
            time.sleep(1.0)  # Rate limiting
            
            print(f"[{idx}/{len(retry_queue)}] Retrying {label}...", end=" ", flush=True)
            
            data = self._fetch_evse(label)
            
            # Check result
            log_entry = self.logger._load_request_log().get(label, {})
            latest_status = log_entry.get("latest_status")
            
            if data and latest_status == 200:
                print(f"✓ Found - {data['location']['name']}")
                results["found"] += 1
                
                # Save to cache and known locations
                known_data = self._load_known_locations()
                if label not in known_data["labels"]:
                    known_data["labels"].append(label)
                    known_data["total_discovered"] = len(known_data["labels"])
                    self._save_known_locations(known_data)
                self._save_chargepoint_data(label, data)
                
            elif latest_status == 404:
                print("✗ Confirmed empty (404)")
                results["confirmed_empty"] += 1
            elif latest_status == 503:
                total_503s = log_entry.get("total_503s", 0)
                print(f"⚠️  Still unavailable (503 x{total_503s})")
                results["still_503"] += 1
            elif latest_status == 0:
                print("⏱️  Still timeout")
                results["still_timeout"] += 1
        
        print(f"\n✅ Retry complete!")
        print(f"   Found: {results['found']}")
        print(f"   Confirmed empty: {results['confirmed_empty']}")
        print(f"   Still 503: {results['still_503']}")
        print(f"   Still timeout: {results['still_timeout']}")
        
        return results
    
    # ===== DATA ACCESS =====
    def get_cached_data(self, label: str) -> Optional[Dict]:
        """Retrieve cached data for a specific label."""
        cache_file = self.DATA_CACHE_DIR / f"{label}.json"
        if cache_file.exists():
            with open(cache_file, 'r') as f:
                return json.load(f)
        return None
    
    def get_all_cached_data(self) -> Dict[str, Dict]:
        """Retrieve all cached chargepoint data."""
        all_data = {}
        for cache_file in self.DATA_CACHE_DIR.glob("*.json"):
            label = cache_file.stem
            with open(cache_file, 'r') as f:
                all_data[label] = json.load(f)
        return all_data
    
    def get_statistics(self) -> Dict:
        """Get statistics about cached data."""
        known_data = self._load_known_locations()
        all_data = self.get_all_cached_data()
        
        # Calculate location stats
        locations = {}
        for label, data in all_data.items():
            loc_id = data['location']['id']
            if loc_id not in locations:
                locations[loc_id] = []
            locations[loc_id].append(label)
        
        # Calculate cache size
        cache_size = sum(
            f.stat().st_size 
            for f in self.DATA_CACHE_DIR.glob("*.json")
        ) / (1024 * 1024)  # MB
        
        return {
            "total_chargepoints": len(known_data["labels"]),
            "unique_locations": len(locations),
            "avg_cps_per_location": len(all_data) / len(locations) if locations else 0,
            "last_discovery": known_data.get("last_updated"),
            "last_refresh": max(
                (data.get("cached_at", "2000-01-01") for data in all_data.values()),
                default=None
            ),
            "cache_directory": str(self.CACHE_DIR.absolute()),
            "cache_size_mb": cache_size,
            "discovery_ranges": known_data.get("discovery_ranges", [])
        }
