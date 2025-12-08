"""
Fetch Tesla Supercharger data from supercharge.info API
Temporary data source until official OCPI feed is available.

Source: https://github.com/supercharge-info/supercharge.info-api
API endpoint: https://supercharge.info/service/supercharge/allSites
"""
import json
import logging
from typing import List, Dict
from urllib.request import urlopen
from urllib.error import URLError, HTTPError

logger = logging.getLogger("pipeline.tesla")

TESLA_API_URL = "https://supercharge.info/service/supercharge/allSites"

def fetch_tesla_superchargers() -> List[Dict]:
    """
    Fetch all Tesla Supercharger sites from supercharge.info API.
    
    Returns:
        List of site dictionaries in supercharge.info format
    
    Raises:
        URLError: If network request fails
        HTTPError: If API returns error status
        ValueError: If response cannot be parsed as JSON
    """
    logger.info(f"Fetching Tesla Supercharger data from {TESLA_API_URL}")
    
    try:
        response = urlopen(TESLA_API_URL, timeout=30)
        data = json.loads(response.read())
        
        if not isinstance(data, list):
            raise ValueError(f"Expected list response, got {type(data)}")
        
        logger.info(f"Retrieved {len(data)} Tesla Supercharger sites globally")
        return data
        
    except HTTPError as e:
        logger.error(f"HTTP error fetching Tesla data: {e.code} {e.reason}")
        raise
    except URLError as e:
        logger.error(f"Network error fetching Tesla data: {e.reason}")
        raise
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse Tesla API response as JSON: {e}")
        raise ValueError(f"Invalid JSON response: {e}")

def filter_uk_sites(sites: List[Dict]) -> List[Dict]:
    """
    Filter Tesla sites to UK only.
    
    Args:
        sites: List of all Tesla sites
        
    Returns:
        Filtered list containing only UK sites
    """
    uk_sites = [
        s for s in sites 
        if s.get("address", {}).get("country") == "United Kingdom"
    ]
    
    # Log public/private split
    public_sites = [s for s in uk_sites if s.get("otherEVs", False)]
    private_sites = [s for s in uk_sites if not s.get("otherEVs", False)]
    
    logger.info(f"Filtered {len(uk_sites)} UK sites from {len(sites)} total "
               f"({len(public_sites)} public, {len(private_sites)} private)")
    return uk_sites
