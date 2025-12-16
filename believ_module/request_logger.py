"""
Request logging and tracking for Believ API calls.
Tracks every request result to enable intelligent retry and analysis.
"""
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

class RequestLogger:
    """
    Logs and tracks all API request results.
    
    Tracks:
    - 200: Found chargepoints
    - 404: Confirmed empty labels
    - 503: Service unavailable (may indicate private chargers)
    - 429: Rate limited
    - Timeouts and other errors
    """
    
    def __init__(self, cache_dir: Path):
        self.cache_dir = cache_dir
        self.request_log_file = cache_dir / "request_log.json"
        self.retry_queue_file = cache_dir / "retry_queue.json"
        
    def _load_request_log(self) -> Dict:
        """Load the complete request log."""
        if self.request_log_file.exists():
            with open(self.request_log_file, 'r') as f:
                return json.load(f)
        return {}
    
    def _save_request_log(self, log: Dict):
        """Save the complete request log."""
        with open(self.request_log_file, 'w') as f:
            json.dump(log, f, indent=2)
    
    def log_request(self, label: str, status_code: int, message: str, 
                    location_id: Optional[int] = None, retry_count: int = 0):
        """
        Log a single request result.
        
        Args:
            label: Chargepoint label (e.g., A0123)
            status_code: HTTP status code (200, 404, 503, 429, etc.)
            message: Descriptive message
            location_id: Location ID if found (200 only)
            retry_count: Number of retries attempted
        """
        log = self._load_request_log()
        
        # Initialize or update entry
        if label not in log:
            log[label] = {
                "first_checked": datetime.now().isoformat(),
                "attempts": []
            }
        
        # Add this attempt
        attempt = {
            "timestamp": datetime.now().isoformat(),
            "status": status_code,
            "message": message,
            "retry_count": retry_count
        }
        
        if location_id is not None:
            attempt["location_id"] = location_id
        
        log[label]["attempts"].append(attempt)
        
        # Update latest status
        log[label]["latest_status"] = status_code
        log[label]["latest_message"] = message
        log[label]["last_checked"] = datetime.now().isoformat()
        
        # Count 503s specifically
        if status_code == 503:
            log[label]["total_503s"] = log[label].get("total_503s", 0) + 1
        
        self._save_request_log(log)
    
    def get_labels_by_status(self, status_code: int) -> List[str]:
        """Get all labels with a specific latest status code."""
        log = self._load_request_log()
        return [
            label for label, data in log.items()
            if data.get("latest_status") == status_code
        ]
    
    def get_uncertain_labels(self) -> List[str]:
        """Get labels with uncertain results (503, timeout)."""
        log = self._load_request_log()
        uncertain = []
        
        for label, data in log.items():
            latest = data.get("latest_status")
            if latest in [503, 0]:  # 0 = timeout/error
                uncertain.append(label)
        
        return uncertain
    
    def get_statistics(self) -> Dict:
        """Get summary statistics of all requests."""
        log = self._load_request_log()
        
        stats = {
            "total_checked": len(log),
            "found": 0,           # 200
            "confirmed_empty": 0, # 404
            "service_unavailable": 0,  # 503
            "timeouts": 0,        # 0
            "other_errors": 0,
            "labels_with_multiple_503s": []  # Might be private chargers
        }
        
        status_breakdown = {}
        
        for label, data in log.items():
            latest = data.get("latest_status")
            
            # Count by latest status
            if latest == 200:
                stats["found"] += 1
            elif latest == 404:
                stats["confirmed_empty"] += 1
            elif latest == 503:
                stats["service_unavailable"] += 1
                
                # Track labels with multiple 503s (potential private chargers)
                total_503s = data.get("total_503s", 0)
                if total_503s >= 2:
                    stats["labels_with_multiple_503s"].append({
                        "label": label,
                        "count": total_503s
                    })
            elif latest == 0:
                stats["timeouts"] += 1
            else:
                stats["other_errors"] += 1
            
            # Status breakdown
            status_breakdown[latest] = status_breakdown.get(latest, 0) + 1
        
        stats["status_breakdown"] = status_breakdown
        stats["potential_private_chargers"] = len(stats["labels_with_multiple_503s"])
        
        return stats
    
    def get_retry_queue(self) -> List[Dict]:
        """Get labels that should be retried."""
        log = self._load_request_log()
        retry_queue = []
        
        for label, data in log.items():
            latest = data.get("latest_status")
            
            # Retry 503 and timeouts
            if latest in [503, 0]:
                retry_queue.append({
                    "label": label,
                    "status": latest,
                    "total_503s": data.get("total_503s", 0),
                    "last_checked": data.get("last_checked"),
                    "attempts": len(data.get("attempts", []))
                })
        
        return retry_queue
    
    def mark_as_definitive(self, label: str):
        """
        Mark a label as having a definitive result (200 or 404).
        Removes from retry queue.
        """
        log = self._load_request_log()
        
        if label in log:
            log[label]["definitive"] = True
            self._save_request_log(log)
