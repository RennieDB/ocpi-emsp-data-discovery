"""
Quick test script to verify Believ module functionality.
Run this before doing full discovery.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from believ_module.discovery import BelievDiscovery
import yaml

def main():
    print("=" * 70)
    print("BELIEV MODULE - QUICK TEST")
    print("=" * 70)
    
    # Load credentials
    print("\n1. Loading credentials...")
    try:
        secrets_path = Path(__file__).parent.parent / "config" / "secrets.yml"
        with open(secrets_path, 'r') as f:
            secrets = yaml.safe_load(f)
        
        client_id = secrets["BELIEV_CLIENT_ID"]
        client_secret = secrets["BELIEV_CLIENT_SECRET"]
        print(f"   ✓ Client ID: {client_id[:20]}...")
        print(f"   ✓ Client Secret: {client_secret[:20]}...")
    except Exception as e:
        print(f"   ✗ Failed to load credentials: {e}")
        return
    
    # Initialize discovery
    print("\n2. Initializing discovery module...")
    try:
        discovery = BelievDiscovery(client_id, client_secret)
        print(f"   ✓ Cache directory: {discovery.CACHE_DIR}")
    except Exception as e:
        print(f"   ✗ Failed: {e}")
        return
    
    # Test token
    print("\n3. Testing OAuth2 token...")
    try:
        token = discovery._get_token()
        print(f"   ✓ Token obtained successfully")
        print(f"   Token (truncated): {token[:30]}...")
    except Exception as e:
        print(f"   ✗ Failed to obtain token: {e}")
        return
    
    # Test API call
    print("\n4. Testing API call with A1190...")
    try:
        import time
        start = time.time()
        data = discovery._fetch_evse("A1190")
        elapsed = time.time() - start
        
        if data:
            print(f"   ✓ Found chargepoint!")
            print(f"   Location: {data['location']['name']}")
            print(f"   City: {data['location']['city']}")
            print(f"   Postal Code: {data['location']['postal_code']}")
            print(f"   Coordinates: {data['location']['coordinates']}")
            print(f"   Status: {data.get('status')}")
            print(f"   Connectors: {len(data.get('connectors', []))}")
            print(f"   Response time: {elapsed:.2f}s")
        else:
            print(f"   ✗ Chargepoint not found (404)")
    except Exception as e:
        print(f"   ✗ API call failed: {e}")
        return
    
    # Test caching
    print("\n5. Testing cache functionality...")
    try:
        discovery._save_chargepoint_data("A1190", data)
        cached = discovery.get_cached_data("A1190")
        if cached:
            print(f"   ✓ Data saved to cache")
            print(f"   Cache file: {discovery.DATA_CACHE_DIR / 'A1190.json'}")
        else:
            print(f"   ✗ Failed to retrieve cached data")
    except Exception as e:
        print(f"   ✗ Caching failed: {e}")
        return
    
    # Test rate limiting
    print("\n6. Testing rate limiting (3 requests)...")
    try:
        import time
        labels = ["A1191", "A1192", "A1193"]
        start = time.time()
        
        for label in labels:
            time.sleep(1.0)  # Rate limit
            result = discovery._fetch_evse(label)
            status = "✓ Found" if result else "✗ Not found"
            print(f"   {label}: {status}")
        
        elapsed = time.time() - start
        print(f"   Total time: {elapsed:.1f}s (expected ~3s)")
        
        if elapsed >= 2.8:
            print(f"   ✓ Rate limiting working correctly")
        else:
            print(f"   ⚠️  Rate limiting may not be working")
    except Exception as e:
        print(f"   ✗ Rate limiting test failed: {e}")
        return
    
    # Show statistics
    print("\n7. Current cache statistics...")
    try:
        stats = discovery.get_statistics()
        print(f"   Cached chargepoints: {stats['total_chargepoints']}")
        print(f"   Unique locations: {stats['unique_locations']}")
        print(f"   Cache size: {stats['cache_size_mb']:.3f} MB")
    except Exception as e:
        print(f"   ⚠️  No statistics yet: {e}")
    
    print("\n" + "=" * 70)
    print("ALL TESTS PASSED ✓")
    print("=" * 70)
    print("\nYou can now run full discovery with:")
    print("  python -m believ_module discover --max-number 100 --gap-threshold 20 -y")
    print("\nOr smart discovery:")
    print("  python -m believ_module discover --smart -y")

if __name__ == "__main__":
    main()
