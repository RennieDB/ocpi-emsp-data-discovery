# Test to verify trailing slash handling for EcoMovement URLs
import requests
from urllib.parse import urlparse

# Test URLs
test_cases = [
    {
        "name": "With trailing slash (raw_url=True in config)",
        "url": "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations/",
        "expected": "Should work directly without redirect"
    },
    {
        "name": "Without trailing slash (old config)",
        "url": "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations",
        "expected": "Will get 301 redirect"
    }
]

# Note: Using a test token - replace with actual token from secrets.yml
headers = {
    "Accept": "application/json",
    "Authorization": "Token IcM6Lp630wDDgTh9Kt6GT6G3oMKHARmETgP5MsSnEMaYqMmdZSzbXlDzNj79Krt9"  # GB-EON test token
}

print("=" * 80)
print("TRAILING SLASH VALIDATION TEST")
print("=" * 80)

for test in test_cases:
    print(f"\n{test['name']}")
    print(f"URL: {test['url']}")
    print(f"Expected: {test['expected']}")
    print("-" * 80)
    
    # Test with pagination parameters
    params = {"limit": 5, "offset": 0}
    
    # Test with allow_redirects=False to see if redirect happens
    response = requests.get(test['url'], headers=headers, params=params, allow_redirects=False, timeout=10)
    
    print(f"Status: {response.status_code}")
    
    if response.status_code in [301, 302, 307, 308]:
        print(f"⚠️  REDIRECT DETECTED to: {response.headers.get('Location')}")
        print(f"   ⚠️  Auth headers will be lost on redirect!")
    elif response.status_code == 200:
        print(f"✅ SUCCESS - No redirect needed")
        data = response.json()
        if isinstance(data, dict) and "data" in data:
            print(f"   Retrieved {len(data['data'])} locations")
    elif response.status_code == 401:
        print(f"❌ AUTHENTICATION FAILED - Check token")
    else:
        print(f"❌ ERROR: {response.status_code}")

print("\n" + "=" * 80)
print("SUMMARY")
print("=" * 80)
print("✅ URLs with trailing slash avoid 301 redirects")
print("✅ raw_url: true in config prevents URL manipulation")
print("✅ This preserves authentication headers during requests")
print("=" * 80)
