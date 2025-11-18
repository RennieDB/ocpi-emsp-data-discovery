import requests
from urllib.parse import urljoin

# Test both URLs to confirm the redirect behavior
urls = [
    "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations?limit=2",      # No slash
    "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations/?limit=2"      # With slash
]

headers = {
    "accept": "application/json", 
    "Authorization": "Token IcM6Lp630wDDgTh9Kt6GT6G3oMKHARmETgP5MsSnEMaYqMmdZSzbXlDzNj79Krt9" #GB-EON
}
#"Authorization": "Token 2GDV21HvWsWmQzm6IawaqapkzkcaxVOXGE7tfQSrN39R4U3X8NAxowdY7eBAmT8E" #GB-IOY
for url in urls:
    print(f"\nTesting: {url}")
    response = requests.get(url, headers=headers, allow_redirects=False)
    print(f"Status: {response.status_code}")
    if response.status_code in [301, 302, 307, 308]:
        redirect_url = response.headers.get('Location')
        print(f"Redirect to: {redirect_url}")
        
        # Convert relative URL to absolute URL
        absolute_redirect_url = urljoin(url, redirect_url)
        print(f"Absolute redirect URL: {absolute_redirect_url}")
        
        # Test the redirect target
        print(f"Testing redirect target...")
        response2 = requests.get(absolute_redirect_url, headers=headers)
        print(f"Final status: {response2.status_code}")
        if response2.status_code == 200:
            print(f"Success! Data length: {len(response2.text)}")
        else:
            print(f"Error: {response2.status_code}")

print("\n" + "="*50)
print("Testing WITH redirects (like your working test):")

for url in urls:
    print(f"\nTesting: {url}")
    response = requests.get(url, headers=headers, allow_redirects=True)  # Follow redirects
    print(f"Final status: {response.status_code}")
    if response.status_code == 200:
        print(f"Final URL: {response.url}")
        print(f"Data length: {len(response.text)}")
    else:
        print(f"Error: {response.status_code}")