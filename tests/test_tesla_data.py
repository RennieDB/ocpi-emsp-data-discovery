"""
Quick test script to fetch and examine Tesla Supercharger data structure.
Run this before implementing the full integration to verify the API response.
"""
import json
from urllib.request import urlopen
from pprint import pprint
from datetime import datetime, timedelta

TESLA_API_URL = "https://supercharge.info/service/supercharge/allSites"

print(f"Fetching Tesla Supercharger data from: {TESLA_API_URL}\n")

try:
    response = urlopen(TESLA_API_URL, timeout=30)
    data = json.loads(response.read())
    
    print(f"✓ Successfully retrieved data")
    print(f"  Type: {type(data)}")
    print(f"  Total sites: {len(data) if isinstance(data, list) else 'N/A'}")
    
    # Find UK sites
    if isinstance(data, list):
        uk_sites = [s for s in data if s.get("address", {}).get("country") in ("United Kingdom", "UK", "GB")]
        print(f"  UK sites: {len(uk_sites)}")
        
        # Analyze statusDays distribution
        if uk_sites:
            status_days_list = [s.get("statusDays", 0) for s in uk_sites]
            print(f"\n{'='*60}")
            print("Status Days Analysis:")
            print(f"{'='*60}")
            print(f"  Min statusDays: {min(status_days_list)}")
            print(f"  Max statusDays: {max(status_days_list)}")
            print(f"  Average statusDays: {sum(status_days_list) / len(status_days_list):.1f}")
            print(f"  Recently updated (statusDays < 7): {sum(1 for d in status_days_list if d < 7)}")
            print(f"  Stale (statusDays > 365): {sum(1 for d in status_days_list if d > 365)}")
            
            # Show example with date calculation
            sample = uk_sites[0]
            status_days = sample.get("statusDays", 0)
            today = datetime.now()
            last_status_change = today - timedelta(days=status_days)
            
            print(f"\n{'='*60}")
            print("Example UK site (first found):")
            print(f"{'='*60}\n")
            pprint(sample, width=100, depth=3)
            
            print(f"\n{'='*60}")
            print("Date Calculation Example:")
            print(f"{'='*60}")
            print(f"  Site: {sample.get('name')}")
            print(f"  Status: {sample.get('status')}")
            print(f"  statusDays: {status_days}")
            print(f"  Today: {today.strftime('%Y-%m-%d')}")
            print(f"  Calculated last_updated: {last_status_change.strftime('%Y-%m-%d')}")
            print(f"  Date Opened: {sample.get('dateOpened', 'N/A')}")
            
            # Show all unique fields
            print(f"\n{'='*60}")
            print("All unique fields found across UK sites:")
            print(f"{'='*60}\n")
            all_fields = set()
            for site in uk_sites[:10]:
                all_fields.update(site.keys())
            for field in sorted(all_fields):
                print(f"  - {field}")
            
            # Check nested structures
            print(f"\n{'='*60}")
            print("Sample nested structures:")
            print(f"{'='*60}\n")
            if "address" in sample:
                print("address structure:")
                pprint(sample["address"], indent=2)
            if "gps" in sample:
                print("\ngps structure:")
                pprint(sample["gps"], indent=2)
        
    else:
        print("\n⚠ Warning: Response is not a list")
        print("Response structure:")
        pprint(data, depth=2)
        
except Exception as e:
    print(f"✗ Error: {e}")
    import traceback
    traceback.print_exc()