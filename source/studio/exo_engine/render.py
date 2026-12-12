"""Experimental Pi3X + MediaPipe controls, without SAM3 or SMPL-X.

The estimated camera and body are approximations, not the upstream Body4D fit.
Run in a separate process with only the intended GPU visible.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import resource, work, setup
from sizes import ego_intrinsics, worker_size

from contextlib import ExitStack
from pathlib import Path
import json
import math
import sys
import time

import cv2
import numpy as np
import torch
from scipy.ndimage import gaussian_filter1d

HERE = Path(__file__).resolve().parent
UPSTREAM = resource('EXO_UPSTREAM')
from casual_exo2ego.lattice import LatticeRenderer
from EgoX.datasets.davis.ego_projection.projection import render_frame
from EgoX.datasets.davis.ego_camera.geometry import depth_edges
from EgoX.datasets.davis.video import decode_rgb, video_writer

STYLE = dict(spacing=1., rod_radius=.012, node_radius=.06, edge_color=(107, 111, 123),
             joint_color=(203, 76, 57), sphere_warps=72, sphere_weft_deg=5.,
             sphere_major_width=6., far=3., supersample=1, smooth_sigma_px=.5)


def normal(v):
    n = np.linalg.norm(v)
    if n < 1e-8:
        raise ValueError('Degenerate orientation')
    return v / n


def fit_ground(points, confidence, masks, cameras):
    """Approximate ground as a near-horizontal dominant lower-image plane."""
    rng = np.random.default_rng(42)
    h, w = points.shape[1:3]
    down = normal(np.mean(cameras[:, :3, 1], axis=0))
    batches = []
    for i in range(0, len(points), 5):
        mask = cv2.resize(masks[i], (w, h), interpolation=cv2.INTER_NEAREST).astype(bool)
        yy, xx = np.mgrid[h//2:h:4, 0:w:4]
        cloud = points[i, yy, xx]; conf = confidence[i, yy, xx]
        good = np.isfinite(cloud).all(-1) & (conf >= .3) & ~mask[yy, xx]
        batches.append(cloud[good])
    cloud = np.concatenate(batches, axis=0)
    if len(cloud) < 100:
        return down, None, 0.
    if len(cloud) > 12000:
        cloud = cloud[rng.choice(len(cloud), 12000, replace=False)]
    best = None; best_count = 0
    for _ in range(300):
        a, b, c = cloud[rng.choice(len(cloud), 3, replace=False)]
        n = np.cross(b-a, c-a)
        if np.linalg.norm(n) < 1e-6:
            continue
        n = normal(n)
        if np.dot(n, down) < 0: n = -n
        if np.dot(n, down) < .8:
            continue
        d = float(n @ a)
        count = int((np.abs(cloud @ n - d) < .08).sum())
        if count > best_count:
            best, best_count = (n, d), count
    if best is None:
        return down, None, 0.
    return best[0], best[1], best_count / len(cloud)


def interpolated(values, valid):
    ids = np.flatnonzero(valid)
    if len(ids) < 3:
        raise ValueError(f'Only {len(ids)} usable world positions')
    return np.stack([np.interp(np.arange(len(values)), ids, values[ids, j]) for j in range(3)], axis=-1)


def estimate_cameras(points, conf, poses, lm, observed, masks):
    count, h, w, _ = points.shape
    raw = np.full((count, 3), np.nan); valid = np.zeros(count, bool)
    for i in range(count):
        if not observed[i]: continue
        eyes = lm[i, [2, 5]]
        good = (eyes[:, 3:5] >= .35).all(axis=1)
        # Nose is a fallback and is explicitly flagged in output.
        coords = eyes[good, :2] if good.any() else lm[i, [0], :2]
        uv = coords.mean(axis=0) * np.array([w / 1920., h / 1080.])
        x, y = np.round(uv).astype(int)
        r = 3
        x0, x1 = max(0, x-r), min(w, x+r+1); y0, y1 = max(0, y-r), min(h, y+r+1)
        if x1 <= x0 or y1 <= y0: continue
        block = points[i, y0:y1, x0:x1]; cb = conf[i, y0:y1, x0:x1]
        person = cv2.resize(masks[i], (w, h), interpolation=cv2.INTER_NEAREST).astype(bool)[y0:y1, x0:x1]
        ok = np.isfinite(block).all(-1) & np.isfinite(cb) & (cb >= .1) & person
        if ok.sum() < 3: continue
        raw[i] = np.median(block[ok], axis=0); valid[i] = True
    down, ground, ground_support = fit_ground(points, conf, masks, poses)
    positions = gaussian_filter1d(interpolated(raw, valid), sigma=1.5, axis=0, mode='nearest')
    velocity = gaussian_filter1d(np.gradient(positions, axis=0), sigma=4., axis=0, mode='nearest')
    global_dir = positions[-1] - positions[0]
    global_dir -= down * np.dot(global_dir, down)
    if np.linalg.norm(global_dir) < 1e-5:
        global_dir = poses[0, :3, 2] - down * np.dot(poses[0, :3, 2], down)
    fallback = normal(global_dir)
    out = np.tile(np.eye(4), (count, 1, 1)); low_motion = []
    for i, velocity_i in enumerate(velocity):
        forward = velocity_i - down * np.dot(velocity_i, down)
        if np.linalg.norm(forward) < .003:
            forward = fallback; low_motion.append(i)
        else:
            forward = normal(forward)
            if np.dot(forward, fallback) < 0: forward = fallback
            fallback = forward
        # Approximate a slightly downward egocentric gaze. No gaze sensor exists;
        # the pitch is a fixed experiment setting, not a measured head rotation.
        forward = normal(forward + .20 * down)
        right = normal(np.cross(down, forward))
        camera_down = normal(np.cross(forward, right))
        out[i, :3, :3] = np.stack((right, camera_down, forward), axis=1)
        out[i, :3, 3] = positions[i]
    return out, raw, valid, low_motion, down, ground, ground_support


# Rounded limb/torso surfaces are an articulated proxy, not a recovered mesh.
BONES = ((11,12,.09),(11,23,.09),(12,24,.09),(23,24,.10),
         (11,13,.065),(13,15,.05),(12,14,.065),(14,16,.05),
         (23,25,.085),(25,27,.065),(24,26,.085),(26,28,.065),
         (27,31,.06),(28,32,.06),
         (15,17,.025),(15,19,.025),(15,21,.025),
         (16,18,.025),(16,20,.025),(16,22,.025))


def projection_geometry():
    width, height = worker_size()
    K = np.array(ego_intrinsics((width, height)), np.float64)
    yy, xx = np.mgrid[:height, :width]
    rays = np.stack([xx, yy, np.ones_like(xx)], -1) @ np.linalg.inv(K).T
    rays /= np.linalg.norm(rays, axis=-1, keepdims=True)
    return (height, width), K, rays


def body_frame(lm_world, screen, source_pose, eye, ego, K, hw):
    height, width = hw
    image = np.full((*hw, 3), 255, np.uint8)
    if not np.isfinite(lm_world).all(): return image, 0
    eye_local = (lm_world[2] + lm_world[5]) * .5
    world = (lm_world - eye_local) @ source_pose[:3, :3].T + eye
    camera = (world - ego[:3, 3]) @ ego[:3, :3]
    spheres = []
    for a, b, radius in BONES:
        if min(screen[a, 3:5].min(), screen[b, 3:5].min()) < .25: continue
        for t in np.linspace(0, 1, 16):
            v = camera[a] * (1-t) + camera[b] * t
            if v[2] <= .09: continue
            xy = K @ v; x, y = xy[:2] / xy[2]
            rad = min(180, max(1, int(K[0,0] * radius / v[2])))
            if -rad <= x < width+rad and -rad <= y < height+rad:
                spheres.append((float(v[2]), int(x), int(y), rad))
    # Per-pixel sphere depth, smooth Lambert shading and silhouette outlines.
    # The overlapping spheres form capsules, with a proper depth buffer.
    zbuffer = np.full(hw, np.inf, np.float32)
    light = normal(np.array([-.4, -.7, -.6]))
    for z, x, y, radius in spheres:
        x0, x1 = max(0,x-radius), min(width,x+radius+1)
        y0, y1 = max(0,y-radius), min(height,y+radius+1)
        if x1 <= x0 or y1 <= y0: continue
        yy, xx = np.mgrid[y0:y1,x0:x1]
        nx, ny = (xx-x)/radius, (yy-y)/radius
        r2 = nx*nx + ny*ny
        inside = r2 <= 1.
        nz = np.sqrt(np.maximum(0., 1.-r2))
        # Projected radius gives the sphere's camera-space radius.
        sphere_radius = radius * z / K[0,0]
        surface_z = z - sphere_radius*nz
        region = zbuffer[y0:y1,x0:x1]
        front = inside & (surface_z < region)
        lambert = np.clip(nx*light[0] + ny*light[1] - nz*light[2], 0, 1)
        color = np.clip(85 + 95*lambert, 0, 255).astype(np.uint8)
        color[nz < .16] = 45
        patch = image[y0:y1,x0:x1]
        patch[front] = color[front,None]
        region[front] = surface_z[front]

    return image, int(np.any(image != 255, axis=-1).sum())


def main():
    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError('Expose exactly one CUDA device')
    scene = HERE / 'scene'; out = HERE / 'renders'; out.mkdir(exist_ok=True)
    points = np.load(scene / 'points.npy', mmap_mode='r')
    depth = np.load(scene / 'depth.npy', mmap_mode='r')
    conf = np.load(scene / 'confidence.npy', mmap_mode='r')
    with np.load(scene / 'cameras.npz', allow_pickle=False) as a:
        source_poses, source_k = a['c2w'].copy(), a['intrinsics'].copy()
    with np.load(HERE / 'pose.npz', allow_pickle=False) as a:
        lm, lm_world, masks, observed = (a[k].copy() for k in ('landmarks','landmarks_world','masks','observed'))
        width, height = int(a['width']), int(a['height'])
    if (width, height) != (1920, 1080):
        raise ValueError('Expected source video 1920x1080 for this experiment')
    if len(points) != 56 or points.shape[:-1] != depth.shape or depth.shape != conf.shape or source_poses.shape != (56,4,4):
        raise ValueError('Pi3X arrays do not match expected 56-frame clip')
    cameras, raw, valid, low_motion, down, ground, ground_support = estimate_cameras(points, conf, source_poses, lm, observed, masks)
    h, w = depth.shape[1:]; rgb = decode_rgb(HERE / 'source.mp4', 56, h, w)
    hw, K, rays = projection_geometry()
    lattice = LatticeRenderer(rays, STYLE, 'cuda:0')
    rel = np.linalg.inv(cameras[0]) @ cameras
    relative_height = None if ground is None else (ground - cameras[:,:3,3] @ down)
    coverage, body_pixels = [], []
    start = time.monotonic()
    with torch.inference_mode(), ExitStack() as stack:
        writers = {name: stack.enter_context(video_writer(out / (name + '.mp4'), hw, 30, faststart=True))
                   for name in ('prior','body4d','lattice')}
        for i in range(56):
            mask = cv2.resize(masks[i], (w, h), interpolation=cv2.INTER_NEAREST).astype(bool)
            # Exclude whole wearer (includes head) to avoid ghost geometry in scene.
            mask = cv2.dilate(mask.astype(np.uint8), np.ones((5,5), np.uint8)).astype(bool)
            base = np.isfinite(points[i]).all(-1) & np.isfinite(conf[i]) & (conf[i] >= .1) & ~depth_edges(depth[i], .03)
            prior, covered, _, _ = render_frame(points[i], rgb[i], depth[i], source_k[i], source_poses[i],
                cameras[i], K, hw, base, mask, 1., radius_source_px=1.5,
                dist_thresh_px=5., exclusion_radius=10., neighbor_filter=True, background=(255.,0.,255.))
            body, bp = body_frame(lm_world[i], lm[i], source_poses[i], cameras[i,:3,3], cameras[i], K, hw)
            grid = lattice.render(rel[i])
            grid = cv2.GaussianBlur(grid, (3,3), sigmaX=.5, sigmaY=.5, borderType=cv2.BORDER_REPLICATE)
            for name, frame in (('prior',prior),('body4d',body),('lattice',grid)):
                writers[name](frame)
            coverage.append(float(covered.mean())); body_pixels.append(bp)
            if i % 5 == 0: print(f'render {i+1}/56', file=sys.stderr, flush=True)
    np.savez_compressed(out / 'cameras.npz', ego_c2w=cameras, raw_eye_world=raw,
                        measured_eye=valid, camera_to_lattice=rel, intrinsics=K, ego_image_hw=hw,
                        ground_down=down, ground_offset=np.nan if ground is None else ground)
    metrics = {'status':'ok', 'method':'experimental MediaPipe pose + Pi3X; proxy body and movement-oriented camera',
               'frames':56, 'fps':30, 'measured_eye_frames':int(valid.sum()),
               'interpolated_eye_frames':np.flatnonzero(~valid).tolist(), 'low_motion_frames':low_motion,
               'fixed_downward_pitch_degrees':float(math.degrees(math.atan(.20))),
               'ground_plane_support':float(ground_support), 'ground_plane_unreliable':ground is None or ground_support < .15,
               'estimated_eye_heights':None if relative_height is None else relative_height.tolist(),
               'projection_coverage':coverage, 'body_visible_pixels':body_pixels,
               'warnings':['Depth on a moving person is approximate; camera direction follows travel, not measured head gaze.',
                           'Ground plane and 3D joints are estimated; body is a rounded proxy, not SMPL-X.',
                           'Entire person mask is excluded from scene projection to prevent ghosting.'],
               'render_seconds':time.monotonic()-start}
    (out / 'metrics.json').write_text(json.dumps(metrics, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps(metrics, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
