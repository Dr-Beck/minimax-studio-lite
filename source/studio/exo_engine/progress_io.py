"""Publish a complete worker snapshot even when Windows readers briefly hold the file."""
import json
import os
import time


def publish_progress(path, fields):
    # Each worker owns a distinct directory and has a single writer.
    tmp = path.with_suffix('.tmp.json')
    value = json.dumps(fields, ensure_ascii=False, indent=2)
    delays = (0, .01, .02, .04, .08, .16, .32, .64)
    for delay in delays:
        if delay:
            time.sleep(delay)
        try:
            tmp.write_text(value, encoding='utf-8')
            os.replace(tmp, path)
            break
        except PermissionError:
            if delay == delays[-1]:
                # Intermediate snapshots may be superseded. Never claim a
                # successful render unless its final receipt is durable.
                if fields.get('status') != 'running':
                    raise
                print('Progress file busy, skipping intermediate snapshot', flush=True)
    print(value, flush=True)
