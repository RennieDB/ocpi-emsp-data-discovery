"""Verify that status_site_bucket aligns with status field for Tesla sites."""
import json
import glob

# Find latest Tesla enriched GeoJSON files
pri_files = sorted(glob.glob('data/output/GB-TSL-PRI/GB-TSL-PRI_sites_*_enriched.geojson'), reverse=True)
pub_files = sorted(glob.glob('data/output/GB-TSL-PUB/GB-TSL-PUB_sites_*_enriched.geojson'), reverse=True)

print("Tesla Status Alignment Verification")
print("=" * 60)

for label, files in [("GB-TSL-PRI (Private)", pri_files), ("GB-TSL-PUB (Public)", pub_files)]:
    if not files:
        print(f"\n{label}: No files found")
        continue
    
    gj = json.load(open(files[0]))
    features = gj['features']
    
    print(f"\n{label}:")
    print(f"  File: {files[0].split('/')[-1]}")
    print(f"  Total sites: {len(features)}")
    
    # Check alignment
    aligned = 0
    misaligned = []
    
    for f in features:
        props = f['properties']
        status = props.get('status', 'None')
        bucket = props.get('status_site_bucket', 'None')
        
        # Map OCPI status to expected bucket
        expected_bucket_map = {
            'OPERATIONAL': 'On Site',
            'PLANNED': 'Planned',
            'INOPERATIVE': 'InOperative',
            'CLOSED': 'Removed',
            'REMOVED': 'Removed',
        }
        
        expected = expected_bucket_map.get(status, bucket)
        
        if bucket == expected:
            aligned += 1
        else:
            misaligned.append({
                'name': props.get('name'),
                'id': props.get('location_id'),
                'status': status,
                'bucket': bucket,
                'expected': expected,
                'evses': props.get('evses_total', 0)
            })
    
    print(f"  Aligned: {aligned}/{len(features)} ({100*aligned/len(features):.1f}%)")
    
    if misaligned:
        print(f"  Misaligned: {len(misaligned)} sites")
        print("\n  Sample misaligned sites:")
        for site in misaligned[:5]:
            print(f"    - {site['name']} (ID: {site['id']})")
            print(f"      status={site['status']}, bucket={site['bucket']}, expected={site['expected']}, EVSEs={site['evses']}")
    
    # Status distribution
    status_counts = {}
    bucket_counts = {}
    for f in features:
        props = f['properties']
        status = props.get('status', 'None')
        bucket = props.get('status_site_bucket', 'None')
        status_counts[status] = status_counts.get(status, 0) + 1
        bucket_counts[bucket] = bucket_counts.get(bucket, 0) + 1
    
    print("\n  Status Distribution:")
    for status, count in sorted(status_counts.items()):
        print(f"    {status:15s}: {count:3d} sites")
    
    print("\n  Status Bucket Distribution:")
    for bucket, count in sorted(bucket_counts.items()):
        print(f"    {bucket:15s}: {count:3d} sites")

print("\n" + "=" * 60)
print("Verification complete!")
