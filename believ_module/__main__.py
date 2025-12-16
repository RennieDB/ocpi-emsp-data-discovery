"""Command-line interface for Believ module."""
import argparse
import sys
from pathlib import Path

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from believ_module.discovery import BelievDiscovery
import yaml

def load_config():
    """Load configuration from secrets.yml"""
    config_path = Path(__file__).parent.parent / "config" / "secrets.yml"
    with open(config_path, 'r') as f:
        secrets = yaml.safe_load(f)
    return {
        "client_id": secrets["BELIEV_CLIENT_ID"],
        "client_secret": secrets["BELIEV_CLIENT_SECRET"]
    }

def cmd_discover(args):
    """Initial discovery of all chargepoints."""
    config = load_config()
    discovery = BelievDiscovery(**config)
    
    print("=" * 70)
    print("BELIEV SEQUENTIAL DISCOVERY (CONSERVATIVE)")
    print("=" * 70)
    total_range = args.max_number - args.start + 1
    print(f"Range: A{args.start:04d} - A{args.max_number:04d}")
    print(f"Total labels: {total_range}")
    print(f"Estimated time: ~{total_range} seconds ({total_range/60:.1f} minutes)")
    print(f"Note: Checks EVERY label sequentially (no skipping)\n")
    
    if not args.yes:
        response = input("Continue? (y/n): ")
        if response.lower() != 'y':
            print("Cancelled.")
            return
    
    discovered = discovery.discover_range(
        start=args.start,
        end=args.max_number,
        resume=True
    )
    
    print(f"\n✓ Discovery complete!")
    print(f"  Found: {len(discovered)} chargepoints")

def cmd_test(args):
    """Test the connection and fetch a sample chargepoint."""
    config = load_config()
    discovery = BelievDiscovery(**config)
    
    print("=" * 70)
    print("BELIEV CONNECTION TEST")
    print("=" * 70)
    
    # Test token
    print("\n1. Testing OAuth2 token...")
    try:
        token = discovery._get_token()
        print(f"   ✓ Token obtained: {token[:20]}...")
    except Exception as e:
        print(f"   ✗ Failed: {e}")
        return
      # Test fetching a known chargepoint
    test_label = args.label or "A1190"
    print(f"\n2. Testing API with label {test_label}...")
    try:
        data = discovery._fetch_evse(test_label)
        if data:
            print(f"   ✓ Found: {data['location']['name']}")
            print(f"   Location: {data['location']['city']}, {data['location']['postal_code']}")
            print(f"   Connectors: {len(data.get('connectors', []))}")
            print(f"   Status: {data.get('status')}")
            
            # Save to cache
            discovery._save_chargepoint_data(test_label, data)
            print(f"\n   ✓ Data saved to cache")
        else:
            # Check request log to see what actually happened
            log = discovery.logger._load_request_log()
            if test_label in log:
                status = log[test_label].get('latest_status')
                message = log[test_label].get('latest_message')
                if status == 404:
                    print(f"   ✗ Not found (404)")
                elif status == 429:
                    print(f"   ❌ Rate limited (429) - max retries exceeded")
                    print(f"   ⚠️  API rate limiting is preventing access")
                elif status == 503:
                    print(f"   ⚠️  Service unavailable (503)")
                elif status == 0:
                    print(f"   ⏱️  Timeout")
                else:
                    print(f"   ✗ Error: {status} - {message}")
            else:
                print(f"   ✗ Request failed (no response)")
    except Exception as e:
        print(f"   ✗ Failed: {e}")
        return
    
    print("\n" + "=" * 70)
    print("CONNECTION TEST SUCCESSFUL ✓")
    print("=" * 70)
    print("\nYou can now run discovery with:")
    print("  python -m believ_module discover")

def cmd_stats(args):
    """Display statistics about cached data."""
    config = load_config()
    discovery = BelievDiscovery(**config)
    
    stats = discovery.get_statistics()
    
    print("=" * 70)
    print("BELIEV CACHE STATISTICS")
    print("=" * 70)
    print(f"Known chargepoints: {stats['total_chargepoints']}")
    print(f"Unique locations: {stats['unique_locations']}")
    print(f"Avg CPs per location: {stats['avg_cps_per_location']:.2f}")
    print(f"Last discovery: {stats['last_discovery']}")
    print(f"Last refresh: {stats['last_refresh']}")
    print(f"Cache directory: {stats['cache_directory']}")
    print(f"Cache size: {stats['cache_size_mb']:.2f} MB")
    
    if stats['discovery_ranges']:
        print(f"\nDiscovery History:")
        for dr in stats['discovery_ranges']:
            print(f"  A{dr['start']:04d}-A{dr['end']:04d}: {dr['discovered']} found at {dr['completed_at']}")

def cmd_retry(args):
    """Retry labels with uncertain results (503, timeout)."""
    config = load_config()
    discovery = BelievDiscovery(**config)
    
    status_filter = args.status if hasattr(args, 'status') else None
    
    print("=" * 70)
    print("BELIEV RETRY UNCERTAIN RESULTS")
    print("=" * 70)
    if status_filter:
        print(f"Filtering by status: {status_filter}\n")
    
    results = discovery.retry_uncertain(status_filter=status_filter)
    
    if results["total"] == 0:
        print("No uncertain results to retry!")

def cmd_analyze(args):
    """Analyze request log and show statistics."""
    config = load_config()
    discovery = BelievDiscovery(**config)
    
    stats = discovery.logger.get_statistics()
    
    print("=" * 70)
    print("BELIEV REQUEST LOG ANALYSIS")
    print("=" * 70)
    print(f"Total labels checked: {stats['total_checked']}")
    print(f"\nResults:")
    print(f"  ✓ Found (200):           {stats['found']}")
    print(f"  ✗ Confirmed empty (404): {stats['confirmed_empty']}")
    print(f"  ⚠️  Service unavailable (503): {stats['service_unavailable']}")
    print(f"  ⏱️  Timeouts:              {stats['timeouts']}")
    print(f"  ❌ Other errors:          {stats['other_errors']}")
    
    print(f"\nStatus Breakdown:")
    for status, count in sorted(stats['status_breakdown'].items()):
        print(f"  {status}: {count}")
    
    # Potential private chargers
    if stats['potential_private_chargers'] > 0:
        print(f"\n🔒 Potential Private Chargers (multiple 503s):")
        print(f"   {stats['potential_private_chargers']} labels with repeated 503 responses")
        print(f"   These may be private/restricted chargepoints\n")
        
        for item in stats['labels_with_multiple_503s'][:10]:  # Show first 10
            print(f"   {item['label']}: {item['count']} x 503")
        
        if len(stats['labels_with_multiple_503s']) > 10:
            remaining = len(stats['labels_with_multiple_503s']) - 10
            print(f"   ... and {remaining} more")
    
    # Retry recommendations
    uncertain = stats['service_unavailable'] + stats['timeouts']
    if uncertain > 0:
        print(f"\n💡 Recommendation:")
        print(f"   {uncertain} labels have uncertain results")
        print(f"   Run: python -m believ_module retry")

def cmd_logs(args):
    """View detailed request logs."""
    config = load_config()
    discovery = BelievDiscovery(**config)
    
    log = discovery.logger._load_request_log()
    
    if not log:
        print("No request log found. Run discovery first.")
        return
    
    print("=" * 70)
    print(f"BELIEV REQUEST LOG ({len(log)} labels)")
    print("=" * 70)
    
    # Filter by status if provided
    if args.status:
        filtered = {k: v for k, v in log.items() if v.get("latest_status") == args.status}
        print(f"Filtered by status {args.status}: {len(filtered)} labels\n")
        log = filtered
    
    # Show summary or detailed
    if args.detailed:
        for label, data in sorted(log.items())[:args.limit]:
            print(f"\n{label}:")
            print(f"  Latest status: {data.get('latest_status')}")
            print(f"  Latest message: {data.get('latest_message')}")
            print(f"  Total attempts: {len(data.get('attempts', []))}")
            if data.get('total_503s'):
                print(f"  Total 503s: {data['total_503s']}")
            print(f"  Last checked: {data.get('last_checked')}")
    else:
        for label, data in sorted(log.items())[:args.limit]:
            status = data.get('latest_status')
            msg = data.get('latest_message')
            total_503s = data.get('total_503s', 0)
            
            if total_503s > 1:
                print(f"{label}: {status} - {msg} [503 x{total_503s}]")
            else:
                print(f"{label}: {status} - {msg}")
    
    if len(log) > args.limit:
        print(f"\n... showing {args.limit} of {len(log)} labels")
        print(f"Use --limit N to show more")

def cmd_list(args):
    """List all cached chargepoints."""
    config = load_config()
    discovery = BelievDiscovery(**config)
    
    all_data = discovery.get_all_cached_data()
    
    if not all_data:
        print("No cached data found. Run discovery first.")
        return
    
    print("=" * 70)
    print(f"CACHED CHARGEPOINTS ({len(all_data)} total)")
    print("=" * 70)
    
    # Group by location
    locations = {}
    for label, data in all_data.items():
        loc_name = data['location']['name']
        if loc_name not in locations:
            locations[loc_name] = []
        locations[loc_name].append(label)
    
    for loc_name in sorted(locations.keys()):
        labels = sorted(locations[loc_name])
        print(f"\n{loc_name}:")
        print(f"  Labels: {', '.join(labels)}")

def main():
    parser = argparse.ArgumentParser(
        description="Believ Chargepoint Discovery Module",
        formatter_class=argparse.RawDescriptionHelpFormatter,        epilog="""
Examples:
  # Test connection first
  python -m believ_module test
  
  # Test with specific label
  python -m believ_module test --label A1190
  
  # Small test discovery (first 100)
  python -m believ_module discover --max-number 100 -y
  
  # Full discovery (all labels, no skipping)
  python -m believ_module discover -y
  
  # Discover specific range
  python -m believ_module discover --start 1000 --max-number 2000 -y
  
  # Retry uncertain results (503, timeout)
  python -m believ_module retry
  
  # Retry only 503s
  python -m believ_module retry --status 503
  
  # Analyze request log
  python -m believ_module analyze
  
  # View request logs
  python -m believ_module logs
  python -m believ_module logs --status 503 --detailed
  
  # View statistics
  python -m believ_module stats
  
  # List all cached chargepoints
  python -m believ_module list
        """
    )
    
    subparsers = parser.add_subparsers(dest='command', help='Command to execute')
    
    # Test command
    parser_test = subparsers.add_parser('test', help='Test connection and API')
    parser_test.add_argument('--label', type=str, default='A1190',
                            help='Label to test (default: A1190)')
    parser_test.set_defaults(func=cmd_test)
      # Discover command
    parser_discover = subparsers.add_parser('discover', help='Sequential discovery')
    parser_discover.add_argument('--start', type=int, default=1,
                                help='Starting label number (default: 1)')
    parser_discover.add_argument('--max-number', type=int, default=3999,
                                help='Maximum label number to check (default: 3999)')
    parser_discover.add_argument('-y', '--yes', action='store_true',
                                help='Skip confirmation prompt')
    parser_discover.set_defaults(func=cmd_discover)    
    # Retry command
    parser_retry = subparsers.add_parser('retry', help='Retry uncertain results')
    parser_retry.add_argument('--status', type=int, 
                             help='Only retry specific status code (e.g., 503)')
    parser_retry.set_defaults(func=cmd_retry)
    
    # Analyze command
    parser_analyze = subparsers.add_parser('analyze', help='Analyze request log')
    parser_analyze.set_defaults(func=cmd_analyze)
    
    # Logs command
    parser_logs = subparsers.add_parser('logs', help='View request logs')
    parser_logs.add_argument('--status', type=int,
                            help='Filter by status code')
    parser_logs.add_argument('--detailed', action='store_true',
                            help='Show detailed information')
    parser_logs.add_argument('--limit', type=int, default=50,
                            help='Maximum number of logs to show (default: 50)')
    parser_logs.set_defaults(func=cmd_logs)
    
    # Stats command
    parser_stats = subparsers.add_parser('stats', help='Show cache statistics')
    parser_stats.set_defaults(func=cmd_stats)
    
    # List command
    parser_list = subparsers.add_parser('list', help='List all cached chargepoints')
    parser_list.set_defaults(func=cmd_list)
    
    args = parser.parse_args()
    
    if not args.command:
        parser.print_help()
        return
    
    args.func(args)

if __name__ == "__main__":
    main()
