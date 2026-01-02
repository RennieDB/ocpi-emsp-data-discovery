"""
Quick test script to inspect AMPECO /evses endpoint structure.
This will help determine if we need to fetch and merge EVSE data.
"""

import requests
import json
from pathlib import Path
from pipeline_secrets import load_pipeline_secrets

def test_ampeco_evses():
    """Fetch first page of EVSE data to inspect structure."""
    
    # Load token from secrets
    secrets_path = Path("config/secrets.yml")
    secrets = load_pipeline_secrets(secrets_path)
    token = secrets.get("EVSMART_AMPECO_TOKEN")
    
    if not token:
        print("ERROR: EVSMART_AMPECO_TOKEN not found in secrets.yml")
        return
      # Try both v2.0 and v2.1 EVSE endpoints
    endpoints = {
        "v2.0 EVSEs (with connectors)": "https://cp.ev-smart.co.uk/public-api/resources/evses/v2.0",
        "v2.1 EVSEs": "https://cp.ev-smart.co.uk/public-api/resources/evses/v2.1",
    }
    
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json"
    }
    
    for name, url in endpoints.items():
        print(f"\n{'='*60}")
        print(f"Testing: {name}")
        print(f"URL: {url}")
        print(f"{'='*60}\n")
        
        try:
            response = requests.get(url, headers=headers, timeout=30)
            
            print(f"Status Code: {response.status_code}")
            print(f"Headers: {dict(response.headers)}\n")
            
            if response.status_code == 200:
                data = response.json()
                
                # Print structure
                print("Response Structure:")
                print(json.dumps({k: type(v).__name__ for k, v in data.items()}, indent=2))
                
                # Print first EVSE if available
                if "data" in data and isinstance(data["data"], list) and len(data["data"]) > 0:
                    print(f"\nFirst EVSE Sample (total: {len(data['data'])}):")
                    print(json.dumps(data["data"][0], indent=2))
                
                # Check pagination info
                if "links" in data:
                    print(f"\nPagination (links):")
                    print(json.dumps(data["links"], indent=2))
                if "meta" in data:
                    print(f"\nMetadata:")
                    print(json.dumps(data["meta"], indent=2))
                    
            else:
                print(f"Error Response:")
                print(response.text[:500])
                
        except Exception as e:
            print(f"ERROR: {e}")
    
    print(f"\n{'='*60}")
    print("Analysis Complete")
    print(f"{'='*60}")

if __name__ == "__main__":
    test_ampeco_evses()
