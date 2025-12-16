"""
Audit script to find all version negotiation logic.
Run this first to map what exists.
"""
import ast
import os
from pathlib import Path

def find_version_negotiation_code():
    """Scan codebase for version negotiation patterns."""
    base_dir = Path(__file__).parent
    patterns = [
        "versions",
        "VersionsNegotiationError",
        "version_detail",
        "credentials",
        "token_c",
        "OCPI-Version"
    ]
    
    results = {}
    
    for py_file in base_dir.rglob("*.py"):
        if "venv" in str(py_file) or "__pycache__" in str(py_file):
            continue
            
        try:
            with open(py_file, 'r', encoding='utf-8') as f:
                content = f.read()
                
            matches = []
            for pattern in patterns:
                if pattern in content:
                    # Find line numbers
                    for i, line in enumerate(content.split('\n'), 1):
                        if pattern in line:
                            matches.append((i, pattern, line.strip()[:80]))
            
            if matches:
                results[str(py_file.relative_to(base_dir))] = matches
        except:
            pass
    
    return results

if __name__ == "__main__":
    results = find_version_negotiation_code()
    print("=== Version Negotiation Code Locations ===\n")
    for file, matches in sorted(results.items()):
        print(f"\n📁 {file}")
        for line_num, pattern, line_text in matches:
            print(f"  Line {line_num:4d} [{pattern:20s}]: {line_text}")