# Performance Optimization Ticket Plan for wels-monorepo Ingestion

## Context

A 1-minute 1920×1080@50fps video (3000 frames) takes ~30 minutes to ingest in Docker — with `WELS_FRAME_STRIDE=2` that is **~1.2 s per processed frame**. The user accepts multi-hour processing for a full match, but at this rate a 60-min match would take ~30 hours. Deliverable: PERF-xx tickets appended to the existing `plan/` directory (same template/format as the refactoring tickets), identifying the bottlenecks, fixing what's fixable without major infra changes, and documenting what isn't.

### Live diagnostic results (verified against the running container during planning)

- **CUDA IS available inside the container**: `torch.cuda.is_available() == True`, torch 2.6.0+cu124, GPU = **NVIDIA GeForce RTX 3060**. The CPU-fallback hypothesis is **ruled out**.
- Therefore the ~1.2 s/processed-frame budget cannot be explained by GPU inference (3 YOLO passes @ 960px FP16 ≈ 100–180 ms on a 3060). The dominant costs are **CPU-side per-frame work**:
  1. **Team classification preprocess defect (verified)**: `team.py:76` (`collect`) and `team.py:141` (`classify`) each run `_preprocess(frame)` — full-frame Gray-World white balance (float32 ops on 1920×1080×3, `color_correction.py:194-205`) + full-frame CLAHE — **once per player**, i.e. 10–15× per frame. Estimated 200–500 ms/frame. Single biggest suspect.
  2. **Court pose YOLO every frame** when no calibration file (the Docker default) — one of the three model passes, redundant for a fixed camera (orchestrator.py:253-260, pose.py:53).
  3. **BoT-SORT, not ByteTrack** (`detection.py:20` `_TRACKER_YAML = "botsort.yaml"`, docstring claims ByteTrack): default botsort.yaml enables sparse-optical-flow global motion compensation — a full-frame CPU pass every frame (~20–60 ms), pointless for a fixed camera.
  4. **Output video always on** (`upload.py:66` always passes `--output-video`): frame copy + drawing + 800×400 court PiP rendered from scratch per frame (court_viz.py:220-279) + 1080p VideoWriter + final ffmpeg transcode ≈ 20–50 ms/frame. Bonus defect: writer opened at `meta.fps` but fed every stride-th frame → annotated video plays at 2× speed at stride=2.
  5. **Tesseract subprocess** every `frame_id % 30 == 0` (~0.6 s of video at 50 fps), 100–300 ms/call; the modulo check is fps-blind and stride-fragile (stride=4 → never fires).
  6. **Decode not stride-aware**: `iter_frames()` (video.py:82-94) full-decodes every source frame and discards non-stride frames after decode.
- **No timing instrumentation exists anywhere** — ticket 1 adds it so every other fix is measurable.
- Config duplication: `upload.py:71` defaults imgsz to `"640"` while docker-compose sets `WELS_DETECTION_IMGSZ=960`.

## Deliverables (all new/edited files in `plan/` only — no source changes)

9 new ticket files + README.md updates:

```
plan/perf-01-stage-timing-and-device-diagnostics.md
plan/perf-02-stride-aware-decode.md
plan/perf-03-court-homography-cadence.md
plan/perf-04-output-video-optional-and-cheaper.md
plan/perf-05-team-preprocess-once-per-frame.md
plan/perf-06-inference-config-hygiene.md
plan/perf-07-scoreboard-ocr-cadence.md
plan/perf-08-cpu-thread-tuning-docker.md
plan/perf-09-throughput-expectations-doc.md
```

Same template as `plan/_TEMPLATE.md`. Guarded tickets (02, 07, 08) carry an explicit "only execute if PERF-01 diagnosis shows X; otherwise close as measured no-op" condition.

## The tickets

- **PERF-01 (P1/M, blocks all others)** — Per-stage timing + device diagnostics. New `ingestion/timing.py` (`StageTimers`, pure stdlib, importable without torch) wrapping each hot-loop stage (decode/pose/person/ball/team/annotate/video_write/ocr/db_write); summary table at the 100-frame log points and end of run. Startup banner: device, `torch.cuda.is_available()`, GPU name, model file names+sizes, imgsz/stride/half, `torch.get_num_threads()`/`cv2.getNumThreads()`. Loud `WELS-DEVICE-FALLBACK:` ERROR sentinel in `cli.py:106-120` (currently a silent warning), detected by `upload.py`'s log streaming and written to a `.warnings` sidecar. **Record in the ticket: planning-time check already confirmed CUDA available (RTX 3060) — the banner is for regression detection and per-stage attribution.**
- **PERF-05 (P1/S)** — Hoist team preprocessing to once per frame. Add `TeamClassifier.preprocess_frame()`; `collect`/`classify` accept the preprocessed frame; orchestrator computes it once per frame for all players. Numerically identical to today (full-frame Gray-World stats must stay full-frame — do NOT preprocess crops only). Expected ~90% reduction of the team stage. Sequential with ING-03 (same file).
- **PERF-03 (P1/M)** — Court homography cadence: new `WELS_COURT_POSE_INTERVAL_S=2.0` setting; run pose+`from_keypoints` every ~N frames once the first homography is found (keep trying every frame until first success); keep last good `CourtMapper`. `0` restores per-frame. Eliminates ~1/3 of model passes.
- **PERF-04 (P2/M)** — Output video optional + cheaper: gate `--output-video` behind `WELS_OUTPUT_VIDEO` (default true); cache the static court background in `court_viz.py` (render once, copy per frame); fix writer fps to `meta.fps / stride` (declared behavior change). Before ING-05 (same files).
- **PERF-06 (P2/S)** — Inference config hygiene: `BallDetector` gets explicit `imgsz` (new `ball_imgsz=640` setting) + `half`; `PoseDetector` gets `half`; tracker selectable via `WELS_TRACKER` with default switching to `bytetrack.yaml` (or repo-local `botsort-nogmc.yaml` with `gmc_method: none` if track quality degrades on the sample) — kills the per-frame optical-flow GMC pass; fix the wrong docstring.
- **PERF-07 (P3/S, guarded)** — OCR cadence: replace `frame_id % 30 == 0` with timestamp-based trigger + `WELS_SCOREBOARD_INTERVAL_S=2.0`; fixes fps-blindness and the stride=4 never-fires bug.
- **PERF-02 (P3/S, guarded)** — Stride-aware decode: `cap.grab()` for skipped frames, `retrieve()` only on stride frames (skips YUV→BGR + copy; do NOT seek for small strides — keyframe re-decode is slower). Honest single-digit-% win.
- **PERF-08 (P3/S, guarded)** — CPU thread tuning: `OMP_NUM_THREADS`/`MKL_NUM_THREADS`/`OPENCV_FFMPEG_THREADS` via compose env + optional `WELS_CV2_THREADS` knob in cli.py. Bounded carve-out from "no infra changes": env vars and comments only, no new services/images. Only if PERF-01 shows CPU stages dominating with pathological thread counts.
- **PERF-09 (P2/S, after PERF-03/05 numbers exist)** — `docs/ingestion/performance.md` with **measured** per-stage numbers, realistic full-match projections per preset ("GPU quality" 960/2/video-on, "GPU fast" 640/3/video-off, "CPU survival" 640/5/video-off/pose-5s), how to read the banner, and the canonical excluded-options list. Plus: single-source inference settings — delete upload.py's `"640"` literal and let `WELS_*` env flow into the subprocess's pydantic-settings.

## README.md updates

1. Append PERF section to the index table (IDs, deps as above; all depend on PERF-01).
2. New **Wave 0: PERF-01** before Wave 1; quick wins PERF-05/06/03/04 interleave with Wave 1; guarded tail (02/07/08) post-diagnosis; PERF-09 last.
3. Amend same-file chains: `orchestrator.py`: PERF-01 → (PERF-03, PERF-07) → ING-01 → ING-02 → ING-05 (never two concurrently); `team.py`: PERF-05 ↔ ING-03 sequential; `visualization/`: PERF-04 → ING-05; `config.py`: PERF-03/06/07/ING-04 additive but sequenced; `upload.py`: PERF-01 → PERF-04 → PERF-09. Add note: **ING-01/ING-02 must preserve PERF-01's timing hooks and banner.**
4. Standing-rules carve-out paragraph: PERF-08 / parts of 04/09 may touch Dockerfile/compose **env config only** — explicit bounded exception.
5. Append to Non-goals (excluded perf ideas, canonical home PERF-09 doc): TensorRT/ONNX export (engine-build fragility; revisit only if GPU runs still too slow), multi-process pipeline parallelism (the forbidden worker-queue infra; tracker needs sequential frames), NVDEC/GPU decode (custom OpenCV/ffmpeg build for a secondary cost), merging 3 YOLOs into one multi-task model (training project), batched multi-frame inference (breaks streaming tracker state), CUDA base-image swap (unnecessary — cu124 wheels bundle the runtime; host driver + toolkit is all that matters, and it already works), post-hoc annotated-video rendering (viable future option; `WELS_OUTPUT_VIDEO=false` covers the need).

## Verification

1. `ls plan/` shows the 9 new perf tickets; README index/waves/chains updated consistently.
2. Each ticket self-contained with file:line evidence, measurable acceptance criteria, and copy-pasteable verification (`make lint && make typecheck`, `cd packages/ingestion && uv run pytest -m "not integration"`, and for measurement: re-run the 1-min sample via `docker compose exec backend ... wels-ingest` comparing PERF-01 stage tables).
3. The live diagnostic facts (CUDA available, RTX 3060, torch 2.6.0+cu124) are recorded in PERF-01 so executing agents don't re-litigate the fallback hypothesis.

No source files are modified by this task; only `plan/*.md`.
