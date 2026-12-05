"""Command-line entry: python -m studio.motion PACK OUTPUT [--text TEXT | --instructions FILE]."""

import argparse
import json
from pathlib import Path

from .core import load_catalog, resolve_timeline, save_timeline


def main():
    parser = argparse.ArgumentParser(description="Build an editable motion timeline from a local catalog; no rendering.")
    parser.add_argument("pack", help="Local folder containing catalog.json and animation files")
    parser.add_argument("output", help="Timeline JSON to write")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--text", help="Action phrases separated by commas or 'затем'")
    group.add_argument("--instructions", help="JSON list of phrases or objects with clip_id/start/duration")
    args = parser.parse_args()
    instructions = args.text if args.text is not None else json.loads(Path(args.instructions).read_text(encoding="utf-8"))
    timeline = resolve_timeline(load_catalog(args.pack), instructions)
    save_timeline(timeline, args.output)
    print(json.dumps(timeline, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
