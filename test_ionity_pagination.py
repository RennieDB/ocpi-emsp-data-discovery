#!/usr/bin/env python3
"""
Test script to verify pagination functionality with IONITY (Eco-Movement API).
This script tests that pagination correctly handles large datasets.
"""

import sys
import os
from pathlib import Path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from ev_ocpi_pipeline import fetch_ocpi_locations, load_secrets
import logging

# Set up logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def test_ionity_pagination():
    """Test pagination with IONITY data (expected to have >1000 locations)."""    # Load secrets
    config_dir = Path(__file__).parent / "config"
    secrets = load_secrets(config_dir / "secrets.yml")
    token = secrets.get("ECO_MOVEMENT_TOKEN_IONITY")
    
    if not token:
        logger.error("No eco_movement_token found in secrets.yml")
        return False
    
    # IONITY configuration
    ionity_base_url = "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations"
    headers = {"Authorization": f"Token {token}"}
    
    logger.info("=" * 80)
    logger.info("Testing IONITY Pagination")
    logger.info("=" * 80)
    
    # Test 1: Fetch with pagination enabled, page size 50 to see multiple pages
    logger.info("\n🔍 Test 1: Paginated fetch (page size 50, limit 150)")
    paginated_locations = fetch_ocpi_locations(
        ocpi_base=ionity_base_url,
        headers=headers,
        enable_pagination=True,
        pagination_size=50,
        limit=150,  # Only fetch 150 to test pagination logic
        timeout=30
    )
    
    if paginated_locations:
        logger.info(f"✅ Paginated fetch successful: {len(paginated_locations)} locations")
        
        # Verify we got the expected number
        if len(paginated_locations) == 150:
            logger.info("✅ Pagination limit respected correctly")
        else:
            logger.warning(f"⚠️  Expected 150 locations, got {len(paginated_locations)}")
            
        # Show first few locations for verification
        for i, location in enumerate(paginated_locations[:3]):
            logger.info(f"   Location {i+1}: {location.get('name', 'N/A')} - {location.get('city', 'N/A')}")
    else:
        logger.error("❌ Paginated fetch failed")
        return False
    
    # Test 2: Fetch without pagination for comparison (should be limited by API default)
    logger.info("\n🔍 Test 2: Non-paginated fetch (for comparison)")
    non_paginated_locations = fetch_ocpi_locations(
        ocpi_base=ionity_base_url,
        headers=headers,
        enable_pagination=False,
        timeout=30
    )
    
    if non_paginated_locations:
        logger.info(f"✅ Non-paginated fetch successful: {len(non_paginated_locations)} locations")
    else:
        logger.error("❌ Non-paginated fetch failed")
        return False
    
    # Test 3: Test pagination with large page size to get more data
    logger.info("\n🔍 Test 3: Large pagination test (page size 1000, no limit)")
    large_paginated_locations = fetch_ocpi_locations(
        ocpi_base=ionity_base_url,
        headers=headers,
        enable_pagination=True,
        pagination_size=1000,
        timeout=60
    )
    
    if large_paginated_locations:
        logger.info(f"✅ Large paginated fetch successful: {len(large_paginated_locations)} locations")
        
        # This should show us if IONITY really has >1000 locations
        if len(large_paginated_locations) > 1000:
            logger.info("🎯 IONITY has >1000 locations - pagination is definitely needed!")
        else:
            logger.info(f"ℹ️  IONITY has {len(large_paginated_locations)} locations total")
    else:
        logger.error("❌ Large paginated fetch failed")
        return False
    
    # Summary
    logger.info("\n" + "=" * 80)
    logger.info("📊 PAGINATION TEST SUMMARY")
    logger.info("=" * 80)
    logger.info(f"Non-paginated fetch:      {len(non_paginated_locations)} locations")
    logger.info(f"Paginated fetch (limit):  {len(paginated_locations)} locations")  
    logger.info(f"Large paginated fetch:    {len(large_paginated_locations)} locations")
    
    # Verify pagination is working correctly
    if len(large_paginated_locations) >= len(non_paginated_locations):
        logger.info("✅ Pagination is working - retrieved >= non-paginated results")
    else:
        logger.warning("⚠️  Pagination retrieved fewer results than non-paginated")
    
    if len(paginated_locations) == 150:
        logger.info("✅ Pagination limit handling is working correctly")
    
    return True

if __name__ == "__main__":
    success = test_ionity_pagination()
    if success:
        logger.info("\n🎉 All pagination tests completed successfully!")
    else:
        logger.error("\n❌ Some pagination tests failed")
        sys.exit(1)
