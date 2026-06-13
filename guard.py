"""Shoulder-surf guard: watches the webcam and pops Edge kiosk windows on all
monitors when someone enters viewing range of the screen.

Modes
  python guard.py              normal: webcam + YuNet face detection
  python guard.py --video f    use a video file as the camera source
  python guard.py --mock       no camera: face count is read from mock_faces.txt
  add --show                   debug preview window with detection boxes

State machine
  PRESENT  owner at desk. A 2nd qualifying face for trigger_frames consecutive
           detections -> BLOCKED (auto-clear).
  AWAY     no face for away_timeout_s. Any qualifying face -> BLOCKED
           (hotkey-clear only: the face is probably the returning owner).
  BLOCKED  auto-clear variant: faces < 2 for clear_delay_s -> PRESENT.
           hotkey-clear variant: only the dismiss hotkey unblocks.
  Hotkeys  dismiss ("I'm back") also starts a cooldown_s grace period;
           pause toggles guarding entirely.
"""

import argparse
import json
import logging
import sys
import threading
import time
from pathlib import Path

import keyboard

from blocker import Blocker

PROJECT_DIR = Path(__file__).resolve().parent
MOCK_FILE = PROJECT_DIR / "mock_faces.txt"

PRESENT, AWAY, BLOCKED = "PRESENT", "AWAY", "BLOCKED"


def load_config():
    with open(PROJECT_DIR / "config.json", encoding="utf-8") as f:
        return json.load(f)


class CameraDetector:
    """YuNet face detection on downscaled frames. Yields qualifying face counts."""

    def __init__(self, config, video=None, show=False):
        import cv2

        self.cv2 = cv2
        self.config = config
        self.show = show
        self.min_ratio = config["min_face_ratio"]
        self.detect_w = config["detect_width"]
        model = str(PROJECT_DIR / config["model_path"])
        self.detector = cv2.FaceDetectorYN.create(model, "", (0, 0), score_threshold=0.7)
        if video:
            self.cap = cv2.VideoCapture(video)
        else:
            self.cap = cv2.VideoCapture(config["camera_index"], cv2.CAP_DSHOW)
        if not self.cap.isOpened():
            raise RuntimeError("Could not open camera/video source")

    def face_count(self):
        """Return the number of qualifying faces in the current frame, or None
        if no frame could be read."""
        cv2 = self.cv2
        ok, frame = self.cap.read()
        if not ok:
            return None
        h, w = frame.shape[:2]
        scale = self.detect_w / w
        small = cv2.resize(frame, (self.detect_w, int(h * scale)))
        self.detector.setInputSize((small.shape[1], small.shape[0]))
        _, faces = self.detector.detect(small)
        count = 0
        if faces is not None:
            for f in faces:
                face_w = f[2]
                if face_w / small.shape[1] >= self.min_ratio:
                    count += 1
                    if self.show:
                        x, y, fw, fh = (int(v / scale) for v in f[:4])
                        cv2.rectangle(frame, (x, y), (x + fw, y + fh), (0, 0, 255), 2)
        if self.show:
            cv2.putText(frame, f"faces: {count}", (10, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
            cv2.imshow("guard preview", frame)
            cv2.waitKey(1)
        return count

    def close(self):
        self.cap.release()
        if self.show:
            self.cv2.destroyAllWindows()


class MockDetector:
    """Reads the face count from mock_faces.txt so the state machine and
    blocker can be tested without any camera."""

    def __init__(self):
        if not MOCK_FILE.exists():
            MOCK_FILE.write_text("1", encoding="utf-8")

    def face_count(self):
        try:
            return int(MOCK_FILE.read_text(encoding="utf-8").strip() or 0)
        except (ValueError, OSError):
            return None

    def close(self):
        pass


class Guard:
    def __init__(self, config, detector):
        self.config = config
        self.detector = detector
        self.blocker = Blocker(config)
        self.state = PRESENT
        self.block_variant = None          # "auto" or "hotkey"
        self.last_face_time = time.monotonic()
        self.consec_threat = 0             # consecutive frames with a threat
        self.clear_since = None            # when faces dropped below threat level
        self.cooldown_until = 0.0
        self.paused = False
        self.lock = threading.Lock()
        self.log = logging.getLogger("guard")

    # ---- hotkey handlers (run on keyboard's thread) ----

    def on_dismiss(self):
        with self.lock:
            self.log.info("hotkey: dismiss / I'm back")
            self.blocker.unblock()
            self.state = PRESENT
            self.block_variant = None
            self.consec_threat = 0
            self.last_face_time = time.monotonic()
            self.cooldown_until = time.monotonic() + self.config["cooldown_s"]

    def on_pause(self):
        with self.lock:
            self.paused = not self.paused
            self.log.info("hotkey: %s", "PAUSED" if self.paused else "RESUMED")
            if self.paused and self.state == BLOCKED:
                self.blocker.unblock()
                self.state = PRESENT
                self.block_variant = None

    # ---- state machine ----

    def step(self, faces):
        now = time.monotonic()
        if faces is None:
            return
        if faces > 0:
            self.last_face_time = now

        if self.state == PRESENT:
            if now - self.last_face_time >= self.config["away_timeout_s"]:
                self.state = AWAY
                self.log.info("no face for %ss -> AWAY", self.config["away_timeout_s"])
                return
            if now < self.cooldown_until:
                return
            if faces >= 2:
                self.consec_threat += 1
                if self.consec_threat >= self.config["trigger_frames"]:
                    self.enter_blocked("auto", f"{faces} faces while present")
            else:
                self.consec_threat = 0

        elif self.state == AWAY:
            if now < self.cooldown_until:
                return
            if faces >= 1:
                self.consec_threat += 1
                if self.consec_threat >= self.config["trigger_frames"]:
                    self.enter_blocked("hotkey", "face appeared while away")
            else:
                self.consec_threat = 0

        elif self.state == BLOCKED:
            if self.block_variant == "auto":
                if faces < 2:
                    if self.clear_since is None:
                        self.clear_since = now
                    elif now - self.clear_since >= self.config["clear_delay_s"]:
                        self.log.info("threat gone for %ss -> unblock",
                                      self.config["clear_delay_s"])
                        self.blocker.unblock()
                        self.state = PRESENT
                        self.block_variant = None
                        self.consec_threat = 0
                else:
                    self.clear_since = None
            # hotkey variant: only on_dismiss() unblocks

    def enter_blocked(self, variant, reason):
        self.log.info("BLOCK (%s-clear): %s", variant, reason)
        self.state = BLOCKED
        self.block_variant = variant
        self.consec_threat = 0
        self.clear_since = None
        self.blocker.block()

    def run(self):
        keyboard.add_hotkey(self.config["hotkey_dismiss"], self.on_dismiss)
        keyboard.add_hotkey(self.config["hotkey_pause"], self.on_pause)
        interval = 1.0 / self.config["fps"]
        self.log.info("guard started (state=%s, dismiss=%s, pause=%s)",
                      self.state, self.config["hotkey_dismiss"],
                      self.config["hotkey_pause"])
        try:
            while True:
                start = time.monotonic()
                with self.lock:
                    if not self.paused:
                        prev = self.state
                        self.step(self.detector.face_count())
                        if self.state != prev:
                            self.log.info("state: %s -> %s", prev, self.state)
                time.sleep(max(0.0, interval - (time.monotonic() - start)))
        except KeyboardInterrupt:
            pass
        finally:
            self.blocker.unblock()
            self.detector.close()
            self.log.info("guard stopped")


def main():
    parser = argparse.ArgumentParser(description="Shoulder-surf screen guard")
    parser.add_argument("--mock", action="store_true",
                        help="read face count from mock_faces.txt instead of camera")
    parser.add_argument("--video", help="use a video file as the camera source")
    parser.add_argument("--show", action="store_true", help="debug preview window")
    args = parser.parse_args()

    config = load_config()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(message)s",
        handlers=[
            logging.FileHandler(PROJECT_DIR / config["log_file"], encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )

    if args.mock:
        detector = MockDetector()
    else:
        detector = CameraDetector(config, video=args.video, show=args.show)

    Guard(config, detector).run()


if __name__ == "__main__":
    main()
