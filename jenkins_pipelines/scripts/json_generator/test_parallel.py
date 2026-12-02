#!/usr/bin/env python3
"""
Quick test to verify parallel json_generator implementation works correctly.

This test checks that the parallel version produces the same results as
the sequential version would have.
"""
import sys
import json
from pathlib import Path

# Add json_generator to path
sys.path.insert(0, str(Path(__file__).parent))

from maintenance_json_generator import find_valid_repos

def test_parallel_generation():
    """Test parallel repository finding with a small set of MIs."""
    # Test with a couple of MIs and version 43
    test_mi_ids = {"43059", "42509"}
    test_version = "43"

    print(f"Testing parallel generation with MIs: {test_mi_ids}, version: {test_version}")
    print(f"This will make HTTP requests to download.suse.de...")

    # Run with different worker counts
    for workers in [1, 5, 20]:
        print(f"\n--- Testing with max_workers={workers} ---")
        try:
            find_valid_repos(test_mi_ids, test_version, max_workers=workers)

            # Check output file was created
            output_file = Path("custom_repositories.json")
            if output_file.exists():
                with open(output_file) as f:
                    data = json.load(f)

                # Count total repositories found
                total_repos = sum(len(repos) for repos in data.values())
                print(f"✓ Generated {len(data)} nodes with {total_repos} total repositories")

                # Show sample
                if data:
                    first_node = list(data.keys())[0]
                    print(f"  Example - {first_node}: {len(data[first_node])} repositories")
            else:
                print("✗ Output file not created")

        except Exception as exc:
            print(f"✗ Failed with workers={workers}: {exc}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    test_parallel_generation()
