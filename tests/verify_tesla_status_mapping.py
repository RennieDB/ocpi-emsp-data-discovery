"""
Verify Tesla status mapping and GeoJSON stroke colors.
Run after processing Tesla data to confirm status distribution.
"""
import pandas as pd
from pathlib import Path
import json

# Find latest Tesla output files
output_dir = Path("data/output")
tesla_dirs = [d for d in output_dir.iterdir() if d.is_dir() and d.name.startswith("GB-TSL")]

print("Tesla Status Mapping Verification")
print("=" * 60)

for tesla_dir in sorted(tesla_dirs):
    cpo_id = tesla_dir.name
    print(f"\n{cpo_id}:")
    
    # Find latest sites CSV
    csv_files = list(tesla_dir.glob(f"{cpo_id}_sites_*.csv"))
    if not csv_files:
        print("  No CSV files found")
        continue
    
    latest_csv = max(csv_files, key=lambda p: p.stat().st_mtime)
    df = pd.read_csv(latest_csv)
    
    # Status distribution
    print(f"\n  Status Distribution (from {latest_csv.name}):")
    status_counts = df['status'].value_counts().sort_index()
    for status, count in status_counts.items():
        pct = (count / len(df)) * 100
        print(f"    {status:15s}: {count:3d} sites ({pct:5.1f}%)")
    
    # Raw Tesla status distribution
    if 'raw_tesla_status' in df.columns:
        print(f"\n  Raw Tesla Status Distribution:")
        raw_counts = df['raw_tesla_status'].value_counts().sort_index()
        for raw_status, count in raw_counts.items():
            mapped = df[df['raw_tesla_status'] == raw_status]['status'].iloc[0] if count > 0 else 'N/A'
            print(f"    {raw_status:15s} → {mapped:15s}: {count:3d} sites")
    
    # Check GeoJSON stroke colors
    geojson_files = list(tesla_dir.glob(f"{cpo_id}_sites_*_enriched.geojson"))
    if geojson_files:
        latest_geojson = max(geojson_files, key=lambda p: p.stat().st_mtime)
        with open(latest_geojson, 'r') as f:
            geojson_data = json.load(f)
        
        print(f"\n  GeoJSON Stroke Colors (from {latest_geojson.name}):")
        stroke_colors = {}
        for feature in geojson_data['features']:
            site_status = feature['properties'].get('status', 'UNKNOWN')
            stroke = feature['properties'].get('style_stroke', '#808080')
            status_bucket = feature['properties'].get('status_site_bucket', 'Unknown')
            key = (stroke, site_status, status_bucket)
            if key not in stroke_colors:
                stroke_colors[key] = 0
            stroke_colors[key] += 1
        
        color_names = {
            '#00AA00': 'Green (Operational)',
            '#FFBF00': 'Orange (Planned)',
            '#FF0000': 'Red (Inoperative)',
            '#000000': 'Black (Closed)',
            '#808080': 'Gray (Unknown)',
        }
        
        for (stroke, site_status, status_bucket), count in sorted(stroke_colors.items()):
            color_desc = color_names.get(stroke, stroke)
            print(f"    {color_desc:25s}: {count:3d} sites (status={site_status}, bucket={status_bucket})")

print("\n" + "=" * 60)
print("Verification complete!")