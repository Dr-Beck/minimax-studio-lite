"""Optional build-time installation of the H3 preview decoder. Never run on render."""
import argparse
import hashlib
import os
from pathlib import Path
import tempfile
import urllib.request

URL = 'https://raw.githubusercontent.com/madebyollin/taehv/main/safetensors/taeh3.safetensors'
SIZE = 22709752
SHA256 = '4fd022bfcab08772fe0536b17ea1a3bbb5625be11e397868d1c5d891863d4c13'


def install(root, source=None):
    destination = Path(root) / 'engine' / 'models' / 'vae_approx' / 'taeh3.safetensors'
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix='.taeh3-', suffix='.tmp', dir=destination.parent, delete=False) as out:
            temporary = Path(out.name)
            digest = hashlib.sha256()
            total = 0
            stream = Path(source).open('rb') if source is not None else urllib.request.urlopen(URL, timeout=60)
            with stream:
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > SIZE:
                        raise ValueError('Decoder file exceeds expected size')
                    digest.update(chunk)
                    out.write(chunk)
            if total != SIZE or digest.hexdigest() != SHA256:
                raise ValueError('Decoder file size or SHA-256 does not match')
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, destination)
        temporary = None
        return destination
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1], help='Studio installation/build root')
    parser.add_argument('--from-file', type=Path, help='Use a local copy instead of downloading')
    args = parser.parse_args()
    print(install(args.root, args.from_file))


if __name__ == '__main__':
    main()
