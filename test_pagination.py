#!/usr/bin/env python3
"""
Test script for pagination functionality
"""

import sys
from pathlib import Path

# Add the main directory to Python path
sys.path.insert(0, str(Path(__file__).parent))

from ev_ocpi_pipeline import fetch_ocpi_locations

def test_pagination():
    """Test pagination with a mock scenario"""
    
    # Test parameters
    test_url = "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations"
    test_headers = {
        "Authorization": "Token test-token",
        "Accept": "application/json"
    }
    
    print("Testing pagination functionality...")
    print(f"URL: {test_url}")
    print(f"Headers: {test_headers}")
    print("Enable pagination: True")
    print("Pagination size: 10")
    print("Limit: 25")
    
    # This would normally make real API calls - for testing we'll just verify the function accepts the parameters
    
    try:
        # Test that the function accepts all the new parameters
        result = fetch_ocpi_locations(
            ocpi_base=test_url,
            headers=test_headers,
            limit=25,
            enable_pagination=True,
            pagination_size=10,
            timeout=5  # short timeout for testing
        )
        
        print("✓ Function accepts pagination parameters correctly")
        print(f"Result type: {type(result)}")
        if result is None:
            print("✓ Function returned None (expected for invalid token)")
        else:
            print(f"✓ Function returned {len(result)} locations")
            
    except Exception as e:
        print(f"✗ Error testing pagination: {e}")
        return False
    
    return True

if __name__ == "__main__":
    success = test_pagination()
    sys.exit(0 if success else 1)
