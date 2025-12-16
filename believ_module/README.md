# Believ Module

Standalone module for discovering Believ chargepoints using their label-based API.

## Quick Start

### 1. Test Connection

First, verify your credentials work:

```powershell
python -m believ_module test
```

This will:
- Obtain an OAuth2 token
- Fetch a sample chargepoint (A1190)
- Save it to cache
- Verify all systems work

### 2. Discover Chargepoints

#### Sequential Discovery (Conservative - Recommended)
Checks EVERY label from A0001 to A3999 sequentially without skipping:

```powershell
# Full discovery (all 3999 labels)
python -m believ_module discover -y

# Test with small range first
python -m believ_module discover --max-number 100 -y

# Discover specific range
python -m believ_module discover --start 1000 --max-number 2000 -y
```

**Why Conservative?**
- ✅ No missed chargepoints
- ✅ Complete coverage of entire range
- ✅ Learn the actual distribution pattern
- ⏱️ Takes ~67 minutes for full range (3999 seconds @ 1 req/sec)

### 3. View Results

```powershell
# Show statistics
python -m believ_module stats

# List all cached chargepoints
python -m believ_module list
```

## Key Features

✅ **Sequential Scanning**: Checks every label without skipping  
✅ **Persistent Cache**: Stores all discovered data  
✅ **Resumable**: Can resume after interruption  
✅ **Rate Limiting**: Built-in 1 req/sec compliance  
✅ **Token Management**: Auto-refreshes OAuth2 tokens  
✅ **Error Handling**: Handles 404, 429, 503 gracefully  
✅ **Progress Tracking**: Saves progress every 10 checks with ETA  

## Cache Structure

```
cache/believ/
├── known_locations.json          # List of discovered labels
├── discovery_progress.json       # Resumable progress
└── chargepoint_data/
    ├── A0005.json               # Individual chargepoint data
    ├── A0023.json
    ├── A0145.json
    └── ...
```

## Performance

| Operation | Labels | Time | Notes |
|-----------|--------|------|-------|
| Test | 1 | ~2 sec | Verify connection |
| Small Test (100) | 100 | ~2 min | Good for testing |
| Medium Test (1000) | 1000 | ~17 min | Validate approach |
| Full Discovery | 3999 | ~67 min | Complete scan |

**Note**: Time based on 1 request/second rate limit (API requirement)

## Resumability

If discovery is interrupted (Ctrl+C, power loss, etc.):
- Progress is saved every 10 checks
- Simply run the same command again
- Discovery automatically resumes from last checkpoint
- No data loss

Example:
```powershell
# Start discovery
python -m believ_module discover -y

# <interrupted at A1234>

# Resume - will continue from A1230 (last checkpoint)
python -m believ_module discover -y
```

## Next Steps

After successful discovery:
1. Analyze the distribution pattern (which ranges have chargepoints)
2. Run `refresh` module for daily updates (to be implemented)
3. Run `export` module to generate OCPI file (to be implemented)
4. Configure pipeline to use the exported file

## Troubleshooting

**Token errors**: Verify credentials in `config/secrets.yml`
**Rate limiting (429)**: The module handles this automatically with retry
**Service unavailable (503)**: Common API response, handled gracefully
**Connection issues**: Check internet connection and API status
**Resume not working**: Delete `cache/believ/discovery_progress.json` to start fresh
