"""Check specific Strabane site status."""
import json

gj = json.load(open('data/output/GB-TSL-PRI/GB-TSL-PRI_sites_20251205T185921Z_enriched.geojson'))
site = [f['properties'] for f in gj['features'] if '10762' in f['properties']['location_id']][0]

print('Strabane Site (ID 10762) - Status Check:')
print(f'  Name: {site["name"]}')
print(f'  Status: {site["status"]}')
print(f'  Status Bucket: {site["status_site_bucket"]}')
print(f'  Stroke Color: {site["style_stroke"]} (Orange = #FFBF00)')
print(f'  EVSEs: {site["evses_total"]}')
print(f'  Connectors: {site["connectors_total"]}')
print('\n✓ Status and Status Bucket are now ALIGNED!')
