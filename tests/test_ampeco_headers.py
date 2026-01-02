"""Test script to verify AMPECO headers are constructed correctly."""

import requests
from pathlib import Path
import sys

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent))

from pipeline_secrets import load_pipeline_secrets, resolve_pipeline_placeholders
from constants import DEFAULT_HEADERS
import yaml

def test_ampeco_headers():
    """Test that AMPECO headers are constructed correctly."""
    
    # Load secrets
    secrets_path = Path("config/secrets.yml")
    secrets = load_pipeline_secrets(secrets_path)
    
    # Load config
    with open("config/cpo_overrides.yml", "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    
    # Get GB-EVS config
    evs_config = config["overrides"]["GB-EVS"]
    
    print("=" * 60)
    print("GB-EVS Configuration Test")
    print("=" * 60)
    
    # Build headers like the pipeline does
    headers = DEFAULT_HEADERS.copy()
    header_config = evs_config.get("headers", {})
    
    print(f"\nDefault headers: {DEFAULT_HEADERS}")
    print(f"\nHeader config from YAML: {header_config}")
    
    # Resolve placeholders
    for key, value in header_config.items():
        if isinstance(value, str):
            try:
                resolved = resolve_pipeline_placeholders(value, secrets)
                headers[key] = resolved
                # Redact for display
                if key.lower() == "authorization":
                    display_value = f"Bearer {resolved.split()[-1][:8]}... (length: {len(resolved)})"
                else:
                    display_value = resolved
                print(f"\nResolved {key}: {display_value}")
            except KeyError as e:
                print(f"\n❌ ERROR resolving {key}: {e}")
                headers[key] = value
        else:
            headers[key] = value
    
    print(f"\n" + "=" * 60)
    print("Final Headers (for request)")
    print("=" * 60)
    for k, v in headers.items():
        if k.lower() == "authorization":
            print(f"  {k}: Bearer {v.split()[-1][:12]}...")
        else:
            print(f"  {k}: {v}")
    
    # Test the actual request
    print(f"\n" + "=" * 60)
    print("Testing API Request")
    print("=" * 60)
    
    url = "https://cp.ev-smart.co.uk/public-api/resources/locations/v1.0"
    print(f"\nURL: {url}")
    print(f"Headers being sent:")
    for k, v in headers.items():
        if k.lower() == "authorization":
            print(f"  {k}: Bearer {v.split()[-1][:12]}...")
        else:
            print(f"  {k}: {v}")
    
    try:
        response = requests.get(url, headers=headers, timeout=10)
        print(f"\nResponse Status: {response.status_code}")
        
        if response.status_code == 200:
            print("✅ SUCCESS! Authentication working correctly")
            data = response.json()
            if "data" in data:
                print(f"   Received {len(data['data'])} locations")
        elif response.status_code == 401:
            print("❌ AUTHENTICATION FAILED")
            print(f"   Response: {response.text[:200]}")
        else:
            print(f"   Response: {response.text[:200]}")
            
    except Exception as e:
        print(f"❌ Request failed: {e}")

if __name__ == "__main__":
    test_ampeco_headers()
