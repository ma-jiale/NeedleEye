# Resident H3 runtime

Default: `ENGINE_MODE=server`, loopback port `30010`, idle timeout 1800 seconds.
The worker starts `sglang serve` on demand using the existing CUDA environment and
memory/offload options. `/health` must return 200 before a request is submitted.
H3 requests use canonical `task`, `conditions`, and `target` fields via
`POST /v1/videos`, poll `GET /v1/videos/{id}`, and download `/content`.
The H3 timing comes from `target.duration_seconds`; do not send fps or num_frames.

The server remains alive between jobs. Idle release uses a monotonic clock and
rechecks queue/busy state under the same lock used for generation. A running
request never times out just because the idle interval has passed.

Cancellation, a failed request, startup failure, or generation timeout closes the
owned process group before permitting another job. This intentionally causes the
next job to cold-start: the installed API does not establish safe in-flight
cancellation. No unrelated process is attached to or killed. An occupied server
port causes startup failure.

Startup timeout is 90 minutes, generation timeout 60 minutes. These are separate
from the idle release interval. Model logs are copied only into the current
job's log. Cold-start time is still expected on first use after release.

## Rollout

Never restart the existing Studio while it has a PROCESSING task. Wait for the
queue to drain. Restart Studio using `scripts/start-studio.sh`; no Nginx change
is required. Confirm two consecutive real jobs reuse the same server PID and
that the second log does not reload weights. Then verify idle shutdown and wake.
Mock tests do not prove real GPU model compatibility or memory release.

Rollback: after the current task finishes, restart Studio with `ENGINE_MODE=job`.
That restores per-job `sglang generate`; it does not retain a loaded model.

## Tests (isolated data, no GPU generation)

```
DATA_ROOT=/tmp/vstudio-tests OUTPUTS_DIR=/tmp/vstudio-tests/outputs \
  /mnt/data/majiale/conda-envs/h3-sglang/bin/python -m unittest discover -s tests -v
```
