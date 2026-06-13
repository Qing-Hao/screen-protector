# Screen-Monitoring Ender — Shoulder-Surf Blocker

Watches the webcam and instantly covers **all monitors** with fullscreen Microsoft Edge
windows showing a boring decoy dashboard whenever someone enters viewing range of your screen.

## How it triggers

| You are... | Trigger | How it clears |
|---|---|---|
| At the desk (your face visible) | A **2nd face** appears for ~0.5 s | Auto-clears 5 s after the extra face is gone, or `Ctrl+Alt+U` |
| Away (no face for 20 s) | **Any face** appears | `Ctrl+Alt+U` only (the face is probably you returning — press it to say "I'm back") |

Hotkeys (global, configurable in `config.json`):
- `Ctrl+Alt+U` — dismiss the block / "I'm back" (also starts a 30 s no-retrigger grace period)
- `Ctrl+Alt+P` — pause/resume the guard entirely

## Setup (on the laptop with a camera)

1. Install Python 3.12+ (`winget install Python.Python.3.12`).
2. In this folder:
   ```
   pip install -r requirements.txt
   ```
3. The face model is already in `models/face_detection_yunet_2023mar.onnx`
   (if missing, download `face_detection_yunet_2023mar.onnx` from
   https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet).
4. Check `config.json`:
   - `edge_path` — adjust if Edge lives elsewhere on that laptop
     (commonly `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`).
   - `camera_index` — `0` is usually the built-in camera; try `1` if wrong.

## Running

```
python guard.py --show     # first run: preview window with detection boxes, for tuning
python guard.py            # normal foreground run (console shows the log)
start_guard.vbs            # double-click: runs hidden in the background, logs to guard.log
```

To stop a hidden background run: Task Manager → end `pythonw.exe`, or press `Ctrl+Alt+P`
to pause it without stopping.

**Autostart at logon (optional):** Task Scheduler → Create Basic Task → trigger "When I
log on" → action "Start a program" → point it at `start_guard.vbs` in this folder.

## Tuning (`config.json`)

- `min_face_ratio` (0.08) — minimum face width as a fraction of the frame for a face to
  count as "in viewing range". Raise it (e.g. 0.12) if people far away still trigger;
  lower it if someone close behind you is missed. Use `--show` to see what qualifies.
- `away_timeout_s` (20) — seconds without your face before away-mode arms.
- `clear_delay_s` (5) — seconds after the intruder leaves before windows auto-close.
- `trigger_frames` (3) — consecutive detections needed to trigger (debounce, ~0.5 s at 6 fps).
- `cooldown_s` (30) — grace period after pressing `Ctrl+Alt+U`.
- `fps` (6) — detection rate. Lower = less CPU.

## Testing without a camera

```
python blocker.py --test    # pops the blocker on all monitors for 5 s, then closes
python guard.py --mock      # state machine runs off mock_faces.txt instead of the camera
```

In mock mode, edit `mock_faces.txt` to contain `0`, `1`, or `2` (simulated face count)
and watch transitions in `guard.log`. You can also feed a video file as a fake camera:
`python guard.py --video somefile.mp4 --show`.

## Notes / limitations

- Edge cold-start takes ~1–2 s, so a fast-moving shoulder-surfer may glimpse the screen
  before the cover lands.
- The blocker uses dedicated Edge profiles (`%TEMP%\edgeguard_*`), so opening/closing it
  never touches your real Edge windows or sign-in.
- Away-mode cannot tell you apart from a stranger (no face recognition — kept lightweight
  on purpose); that's why away-mode blocks only clear via the hotkey.
