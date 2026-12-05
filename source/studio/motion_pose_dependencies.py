"""Recover pinned OpenCV Zoo support models when building a Studio distribution."""
import hashlib
import shutil
import tempfile
import urllib.request
from pathlib import Path

from .patch_installer import SMALL_MODELS
from .storage import StudioError

ZOO_REVISION = '48b10fa505aeb51fbd127fc60a5c660040e823b7'
ASSET_FOLDER = 'studio/motion_pose_assets/'


def prepare_for_distribution(root):
    for name, expected in SMALL_MODELS.items():
        if not name.startswith(ASSET_FOLDER):
            continue
        target = Path(root) / name
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == expected:
            continue
        family = target.stem.removesuffix('_2023mar')
        url = f'https://media.githubusercontent.com/media/opencv/opencv_zoo/{ZOO_REVISION}/models/{family}/{target.name}'
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix='.tmp', delete=False) as temp:
            staging = Path(temp.name)
        try:
            with urllib.request.urlopen(url, timeout=60) as response, staging.open('wb') as output:
                shutil.copyfileobj(response, output)
            if hashlib.sha256(staging.read_bytes()).hexdigest() != expected:
                raise StudioError(f'Не совпала контрольная сумма {target.name} из OpenCV Zoo.')
            staging.replace(target)
        finally:
            staging.unlink(missing_ok=True)
