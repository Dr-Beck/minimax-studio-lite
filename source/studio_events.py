"""studio-events --watch [--job-id ID]: pushed job events as NDJSON."""
import argparse
import json
import sys
import threading
from pathlib import Path
from studio.agent_notifications import stream


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch',action='store_true')
    parser.add_argument('--job-id')
    args=parser.parse_args()
    stopped=threading.Event()
    signatures={}
    try:
        for job in stream(Path(__file__).resolve().parent,args.job_id,stopped):
            data=json.dumps(job,ensure_ascii=False,separators=(',',':'))
            jid=job.get('job_id')
            if signatures.get(jid)==data:continue
            signatures[jid]=data
            print(data,flush=True)
    except KeyboardInterrupt:
        stopped.set()


if __name__=='__main__':main()
