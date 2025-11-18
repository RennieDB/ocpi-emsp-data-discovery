#!/usr/bin/env python3
"""
Test script to verify cpo_overrides.yml is loading correctly.
"""

import sys
import os
from pathlib import Path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from ev_ocpi_pipeline import load_yaml
import json

def test_overrides_loading():
    """Test that the cpo_overrides.yml file loads correctly."""
    
    config_dir = Path(__file__).parent / "config"
    overrides_file = config_dir / "cpo_overrides.yml"
    
    print(f"Checking file: {overrides_file}")
    print(f"File exists: {overrides_file.exists()}")
    
    if overrides_file.exists():
        print(f"File size: {overrides_file.stat().st_size} bytes")
        
        # Load the overrides
        overrides = load_yaml(overrides_file)
        print(f"Loaded overrides type: {type(overrides)}")
        print(f"Overrides keys: {list(overrides.keys())}")
        
        # Check if 'overrides' key exists
        if 'overrides' in overrides:
            overrides_section = overrides['overrides']
            print(f"Overrides section type: {type(overrides_section)}")
            if overrides_section is not None:
                print(f"Override entries found: {list(overrides_section.keys())}")
            else:
                print("ERROR: overrides section is None")
                print("This suggests a YAML structure issue")
            
            # Check specific entries
            for key in ['GB-EON', 'GB-IOY', 'GB-CPI']:
                if key in overrides['overrides']:
                    entry = overrides['overrides'][key]
                    print(f"\n{key}:")
                    print(f"  operator_name: {entry.get('operator_name')}")
                    print(f"  ocpi_base: {entry.get('ocpi_base')}")
                    print(f"  enable_pagination: {entry.get('enable_pagination')}")
                    print(f"  pagination_size: {entry.get('pagination_size')}")
                else:
                    print(f"\n{key}: NOT FOUND")
        else:
            print("ERROR: 'overrides' key not found in loaded data")
            print(f"Full content: {json.dumps(overrides, indent=2)}")
    else:
        print("ERROR: cpo_overrides.yml file not found")

if __name__ == "__main__":
    test_overrides_loading()
