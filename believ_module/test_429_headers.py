"""
Test script to inspect 429 rate limit response headers.
This will help us understand what the API is telling us about rate limits.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import requests
import yaml
from datetime import datetime
import time
import json

def test_429_headers():
    print("=" * 70)
    print("BELIEV API - 429 RATE LIMIT HEADER INSPECTION")
    print("=" * 70)
    
    # Load credentials
    secrets_path = Path(__file__).parent.parent / "config" / "secrets.yml"
    with open(secrets_path, 'r') as f:
        secrets = yaml.safe_load(f)
    
    client_id = secrets["BELIEV_CLIENT_ID"]
    client_secret = secrets["BELIEV_CLIENT_SECRET"]
    
    # Get token
    print("\n1. Obtaining OAuth2 token...")
    token_response = requests.post(
        "https://api.believ.com/oauth/token",
        headers={"Accept": "application/json"},
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret
        }
    )
    token = token_response.json()["access_token"]
    print(f"   ✓ Token obtained: {token[:20]}...")
    
    # Make rapid requests to trigger 429
    print("\n2. Making rapid requests to trigger 429...")
    print("   (This will deliberately trigger rate limiting)\n")
    
    test_labels = ["A1190", "A1191", "A1192", "A1193", "A1194"]
    
    for i, label in enumerate(test_labels, 1):
        timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        print(f"[{timestamp}] Request {i}: {label}")
        
        response = requests.get(
            f"https://api.believ.com/1.0/evses/{label}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json"
            }
        )
        
        status = response.status_code
        print(f"             Status: {status}")
        
        if status == 429:
            print(f"\n   🎯 Got 429 Rate Limited! Inspecting headers...\n")
            print("   " + "=" * 60)
            print("   RESPONSE HEADERS:")
            print("   " + "=" * 60)
            
            for header, value in response.headers.items():
                print(f"   {header}: {value}")
            
            print("\n   " + "=" * 60)
            print("   KEY RATE LIMIT HEADERS:")
            print("   " + "=" * 60)
            
            # Check for common rate limit headers
            retry_after = response.headers.get('Retry-After')
            x_rate_limit = response.headers.get('X-RateLimit-Limit')
            x_rate_remaining = response.headers.get('X-RateLimit-Remaining')
            x_rate_reset = response.headers.get('X-RateLimit-Reset')
            x_retry_after = response.headers.get('X-Retry-After')
            
            if retry_after:
                print(f"   ✓ Retry-After: {retry_after}")
                print(f"     → API suggests waiting {retry_after} seconds")
            else:
                print(f"   ✗ Retry-After: Not provided")
            
            if x_rate_limit:
                print(f"   ✓ X-RateLimit-Limit: {x_rate_limit}")
            else:
                print(f"   ✗ X-RateLimit-Limit: Not provided")
            
            if x_rate_remaining:
                print(f"   ✓ X-RateLimit-Remaining: {x_rate_remaining}")
            else:
                print(f"   ✗ X-RateLimit-Remaining: Not provided")
            
            if x_rate_reset:
                print(f"   ✓ X-RateLimit-Reset: {x_rate_reset}")
                try:
                    reset_time = datetime.fromtimestamp(int(x_rate_reset))
                    print(f"     → Resets at: {reset_time.strftime('%H:%M:%S')}")
                except:
                    pass
            else:
                print(f"   ✗ X-RateLimit-Reset: Not provided")
            
            if x_retry_after:
                print(f"   ✓ X-Retry-After: {x_retry_after}")
            else:
                print(f"   ✗ X-Retry-After: Not provided")
            
            # Check response body for additional info
            print("\n   " + "=" * 60)
            print("   RESPONSE BODY:")
            print("   " + "=" * 60)
            try:
                body = response.json()
                print("   " + json.dumps(body, indent=4).replace("\n", "\n   "))
            except:
                print(f"   {response.text[:200]}")
            
            # Calculate actual time between requests
            if i > 1:
                print("\n   " + "=" * 60)
                print("   TIMING ANALYSIS:")
                print("   " + "=" * 60)
                print(f"   Request #{i} was made immediately after request #{i-1}")
                print(f"   API's documented rate limit: 1 request/second")
                print(f"   Actual behavior: Got 429 with NO delay between requests")
            
            break  # Stop after first 429
        
        elif status == 200:
            data = response.json()
            location = data.get('location', {}).get('name', 'Unknown')
            print(f"             Found: {location}")
        else:
            print(f"             Other status: {status}")
        
        # NO DELAY - deliberately rapid fire to trigger 429
        # (Normally we'd wait 1 second)
    
    print("\n" + "=" * 70)
    print("TEST COMPLETE")
    print("=" * 70)
    print("\nNext steps:")
    print("1. Check if 'Retry-After' header is present")
    print("2. If present, we should use that value instead of exponential backoff")
    print("3. If not present, we need to contact Believ about their rate limit implementation")

if __name__ == "__main__":
    test_429_headers()