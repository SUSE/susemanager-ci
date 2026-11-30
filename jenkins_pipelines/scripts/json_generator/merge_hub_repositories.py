#!/usr/bin/env python3
"""Merge the sles and micro maintenance_json_generator.py outputs into one hub custom_repositories.json.

server/proxy mean different repositories per variant, so they are relabelled
*_non_transactional (sles run) and *_transactional (micro run). The flat server/proxy keys are not
written: a flat key would hide which variant it holds. Every other key is shared.
"""
import argparse
import json
import logging

SPLIT_KEYS = ("server", "proxy")


def merge(sles: dict, micro: dict) -> dict:
    return merge_with_conflicts(sles, micro)[0]


def merge_with_conflicts(sles: dict, micro: dict) -> tuple[dict, list[str]]:
    """merge() plus the shared keys that differ between the two runs (the micro one is kept)."""
    conflicts: list[str] = []
    merged = {k: v for k, v in sles.items() if k not in SPLIT_KEYS}
    for key, repos in micro.items():
        if key in SPLIT_KEYS:
            continue
        if key in merged and merged[key] != repos:
            logging.warning(f"{key} differs between the sles and micro runs, keeping the micro one")
            conflicts.append(key)
        merged[key] = repos
    for key in SPLIT_KEYS:
        if key in sles:
            merged[f"{key}_non_transactional"] = sles[key]
        if key in micro:
            merged[f"{key}_transactional"] = micro[key]
    return merged, sorted(conflicts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sles", required=True, help="generator output for the sles variant")
    parser.add_argument("--micro", required=True, help="generator output for the micro variant")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)

    with open(args.sles, encoding="utf-8") as f:
        sles = json.load(f)
    with open(args.micro, encoding="utf-8") as f:
        micro = json.load(f)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(merge(sles, micro), f, indent=2, sort_keys=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    main()
