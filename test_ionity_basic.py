#!/usr/bin/env python3
"""
Simple test to verify IONITY API access without pagination.
"""

import sys
import os
from pathlib import Path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from ev_ocpi_pipeline import fetch_ocpi_locations, load_secrets
import logging

# Set up logging
logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def test_ionity_basic():
    """Test basic IONITY API access."""
    
    # Load secrets
    config_dir = Path(__file__).parent / "config"
    secrets = load_secrets(config_dir / "secrets.yml")
    token = secrets.get("ECO_MOVEMENT_TOKEN_IONITY")
    
    if not token:
        logger.error("No ECO_MOVEMENT_TOKEN_IONITY found in secrets.yml")
        return False
    
    logger.info(f"Using token: {token[:20]}...")
    
    # IONITY configuration
    ionity_base_url = "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations"
    headers = {
        "Authorization": f"Token {token}",
        "Accept": "application/json"
    }
    
    logger.info("Testing basic IONITY API access (no pagination)")
    
    # Test basic fetch
    locations = fetch_ocpi_locations(
        ocpi_base=ionity_base_url,
        headers=headers,
        enable_pagination=False,
        limit=5,  # Just get 5 locations to test
        timeout=30
    )
    
    if locations:
        logger.info(f"✅ Basic fetch successful: {len(locations)} locations")
        for i, location in enumerate(locations[:3]):
            logger.info(f"   Location {i+1}: {location.get('name', 'N/A')} - {location.get('city', 'N/A')}")
        return True
    else:
        logger.error("❌ Basic fetch failed")
        return False

if __name__ == "__main__":
    success = test_ionity_basic()
    if success:
        logger.info("🎉 Basic API test successful!")
    else:
        logger.error("❌ Basic API test failed")
        sys.exit(1)
