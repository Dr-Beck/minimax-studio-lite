# Motion assembly: catalog and timeline

This standalone first slice imports a local pack, matches whole action phrases,
and exports an editable JSON timeline. It does not render, blend, retarget, or
generate video from that timeline. The separate experimental Kimodo bridge
supports both an authored phone scene and new text-conditioned scenes.

In Studio Motion select **С нуля**, describe the movement and choose its duration.
**Сгенерировать движение** runs the separate local Kimodo installation, stores the
new source motion, and renders the primary and side previews. Scrub to a frame
to edit a joint, orbit and save a camera key, or adjust the chair. Save and
recalculate the previews. **Сгенерировать видео** uses the primary preview as a
Ref2VA video reference and displays the resulting scene take on the same page.
The external console uses the same saved scene with `studio_read(kind="motion")`
and `studio_do` actions `motion_generate`, `motion_patch`, `motion_render` and
`motion_video`. Pass the scene index and current project revision with each edit. `motion_install` accepts `mode: "import"` for the separate CPU import and preview environment, or `mode: "full"` (the default) for full Kimodo. Read `motion_config` for readiness. When rendering an imported motion, `motion_render` always uses its saved skeleton and does not generate a new text-conditioned movement.

For a new description, the explicit `plan` action uses the configured Studio
writer when the offline chair recognizer does not match. Only the submitted text
and duration are sent to the selected writer; a cloud provider receives that
text according to the user's existing settings. It returns editable segments,
`source_text`, `duration`, `status` and `notice`. The proposal does not change
the project: apply and save it to persist the source and edited segments. If the
writer is unavailable or its result fails validation, the unchanged source is
returned with `writer_unavailable_or_invalid`. Descriptions over ten seconds
must be divided into valid segments before direct generation. Direct generation
never calls the writer. The agent can read `studio_catalog(topic="motion")` for
the same Kimodo guidance and call `motion_plan` with `segments`.

A pack is a directory containing UTF-8 `catalog.json` and the files referenced
by it. Example (filenames and license here illustrate the format; this example
does not provide or license any animation):

```json
{
  "schema_version": 1,
  "pack": {"id": "my-pack", "name": "My pack", "license": "CC0-1.0", "source": "https://example.org"},
  "clips": [
    {"id": "walk.forward", "file": "animations/walk.glb", "animation": "Walk", "duration": 2.0,
     "aliases": {"ru": ["идёт вперёд", "идти вперед"], "en": ["walk forward"]},
     "metadata": {"category": "locomotion"}}
  ]
}
```

IDs are pack-author-assigned stable IDs, distinct from filenames and optional
`animation` names inside a multi-action GLB. Pack and clip metadata are retained
when importing. The creator of a pack must supply correct attribution and
license information. A missing animation remains visible as `missing_file`;
paths must be relative to the pack folder. Matching is case-insensitive and
normalizes ё/е but does not infer intent or conjugations. Unknown phrases and
IDs remain `unresolved`; duplicate aliases yield `ambiguous` with candidates.

From the project root:

```
runtime/python/python.exe -m studio.motion PATH_TO_PACK timeline.json --text "идёт вперёд, затем села"
runtime/python/python.exe -m studio.motion PATH_TO_PACK timeline.json --instructions actions.json
```

The second form accepts for example `[{"text":"шаг", "clip_id":"walk.forward", "start":0, "duration":2}]`.
Times are seconds. Explicit instruction times take precedence. Otherwise the
clip's optional `duration` supplies duration and each start follows the previous
end, beginning at zero. After an unknown duration, subsequent starts remain
unset until an explicit start restores the timing. Catalogs without durations
remain supported. Edit the
exported JSON directly. Python API: `load_catalog(folder)`,
`resolve_timeline(catalog, text_or_ordered_list)`, `save_timeline(timeline, path)`.
The caller retains the pack path; timeline `file` paths are pack-relative.

## Experimental Kimodo phone scene

`studio.motion.kimodo_scene` uses the separately installed Kimodo environment
and its existing `selected.npz` motion and `phone-orbit/actor.npz` assets.
It renders a neutral phone screen with a Play button; personal source video is
optional. It does not alter the original scene or the daily Studio installation.

`create_scene(source_scene, destination)` copies the input motion and creates
`scene.json`, refusing to overwrite a nonempty destination. `update_scene`
deep-merges a partial change into that file, keeping unrelated fields.
`validate_scene` checks a proposed full configuration without writing.
`render_scene(scene_dir, kimodo_python, source_video=None, *, kimodo_root=None,
renderer_python=None, cancelled=None)` returns paths for two synchronized MP4s,
two contact stills and a per-frame camera-samples JSON. Rendering is synchronous;
callers should use a background worker and set `cancelled` on shutdown. A new
render never overwrites previous videos. Intermediate skin vertices and tracks
are stored in a temporary directory and removed when rendering finishes.

In `scene.json`, `event_time` is the Play contact time in seconds. `pose`
contains `palm_roll_degrees`, `gaze_strength` and `contact_offset` (metres).
`camera_points` are ordered objects with `time`, `eye` and `target`; optional
`anchor: "play"` makes time relative to Play, otherwise it is absolute. With no
points the authored orbit is used, and `orbit_side` selects `left` or `right`.
The sample JSON can seed camera points before editing the authored orbit.
These controls edit only this phone scene: general pose editing, GLB assembly,
and retargeting remain separate work.
