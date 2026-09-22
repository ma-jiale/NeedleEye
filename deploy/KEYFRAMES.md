# FL2VA keyframe inputs

Branch: `feat/h3-keyframe-inputs`.

## Repository audit

The existing UI only previewed local images. Task schemas had no frame IDs, and
both resident HTTP and legacy CLI requests hardcoded `t2va` with no conditions.
This implementation adds the missing upload/storage/API/runtime connection.
Existing untracked `inputs/` data is preserved and now ignored by Git.

## Use

Add an image, enter motion/camera instructions, and generate. Adding an optional
last frame creates a first+last-frame request. Click a thumbnail to replace it.
Removing the first frame while retaining the last blocks submission and shows
an add-first-frame entry. Recreate/retry restores the saved image references.

Uploads are separate authenticated binary POSTs to `api/images` (maximum 15 MiB
per image), so two images do not exceed Nginx's existing 20 MiB request limit.
The server decodes PNG/JPEG/WebP, rejects animated/invalid/oversized images,
applies EXIF orientation, composites transparency onto white, and stores a
metadata-free PNG under DATA_ROOT/uploads/<owner-hash>/<random-id>.png.
Maximum dimensions: 8192 per side and 16 million pixels; minimum side: 32.
GET api/images/{id} requires the owning account and returns private/no-store.
Clients never submit server paths or arbitrary remote URLs.

Task JSON retains first_frame_id and last_frame_id; old text tasks load with null
IDs. Image records are retained for reuse, even after a task is deleted. Removed
unsubmitted uploads may remain on disk; automatic garbage collection is not part
of this change. Do not manually remove images referenced by queued/history tasks.

## Model mapping

- No frames: task=t2va, conditions=[]
- First frame: task=fl2va, image/keyframe at frame_index=0
- First+last: task=fl2va, ordered image/keyframe entries at 0 and -1

Each condition uses `type`, `role`, `uri` and `frame_index`. Both execution modes
use the same builder. H3 handles target-canvas fitting; differing source/output
ratios may crop the image. `auto` uses the first keyframe's geometry.

## Validation

Run with isolated data paths (never import the server in tests with live DATA_ROOT):

```
DATA_ROOT=/tmp/vstudio-keyframe-suite OUTPUTS_DIR=/tmp/vstudio-keyframe-suite/outputs \
  /mnt/data/majiale/conda-envs/h3-sglang/bin/python -m unittest discover -s tests -v
node tests/keyframes_ui.cjs
```

The three request shapes were also validated against the installed SGLang
`minimax_h3_validate_canonical_request` function. This verifies its actual
keyframe contract without GPU allocation. Mock HTTP/CLI tests are not proof of
real generated video quality or visual adherence to the input images.

## Deployment / GPU acceptance

This branch does not restart production or change Nginx. On inspection, neither
7860 nor 30010 was listening, and no tasks were queued/running. Start the updated
Studio through its normal deployment procedure. Reusing only the new frontend
with an old backend is insufficient: the upload API must be deployed as well.

Before declaring GPU acceptance complete, generate a 4-second first-frame sample
and a 4-second first+last-frame sample, inspect the start/end content and streams,
and confirm the logs encode the keyframe conditions. Keep the existing runtime
and memory/offload settings. Do not launch an extra model beside an active job.
