"""กล้อง: จับภาพด้วย OpenCV (เว็บแคม / URL มือถือ) หรือภาพจำลอง แล้วส่งเป็น MJPEG"""
import base64
import threading
import time
from typing import Iterator

try:  # เครื่องที่ลง OpenCV ไม่ได้ (เช่น Termux) ยังรันโปรแกรมได้ แค่ไม่มีภาพ
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover
    cv2 = None
    np = None

# JPEG ขนาดเล็กใช้แทนเมื่อไม่มี OpenCV
_TINY_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9PDkzODdASFxOQERXRTc4UG1RV19iZ2hnPk1x"
    "eXBkeFxlZ2P/2wBDARESEhgVGC8aGi9jQjhCY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2P/wAAR"
    "CAAIAAgDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEG"
    "E1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWG"
    "h4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEB"
    "AQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYk"
    "NOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0"
    "tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDk6KKKAP/Z"
)

RETRY_S = 2.0
JPEG_QUALITY = 70
WIDTH, HEIGHT = 640, 360


def _encode(frame) -> bytes | None:
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return buf.tobytes() if ok else None


def _nosignal_jpeg() -> bytes:
    if cv2 is None:
        return _TINY_JPEG
    img = np.full((HEIGHT, WIDTH, 3), 40, np.uint8)
    cv2.putText(img, "NO SIGNAL", (190, 190), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (200, 200, 200), 3)
    return _encode(img) or b""


def _sim_frame(t: float):
    img = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
    img[:] = (60, 50, 40)
    cv2.rectangle(img, (0, HEIGHT // 2), (WIDTH, HEIGHT), (50, 70, 50), -1)
    x = int((t * 80) % (WIDTH + 80)) - 40
    cv2.rectangle(img, (x, 120), (x + 60, 240), (60, 120, 220), -1)
    cv2.putText(img, "SIM", (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (255, 255, 255), 3)
    cv2.putText(img, time.strftime("%H:%M:%S"), (20, HEIGHT - 20), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    return img


class CameraStream:
    def __init__(self, source: str, fps: int = 15) -> None:
        self.source = source
        self.fps = fps
        self.device: int | str = int(source) if source.isdigit() else source
        self.latest_jpeg: bytes | None = None
        self.connected = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._cond = threading.Condition()
        self._seq = 0
        self._nosignal = _nosignal_jpeg()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="camera", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None

    def _publish(self, jpeg: bytes) -> None:
        with self._cond:
            self.latest_jpeg = jpeg
            self.connected = True
            self._seq += 1
            self._cond.notify_all()

    def _set_disconnected(self) -> None:
        with self._cond:
            self.connected = False
            self._cond.notify_all()

    def _run(self) -> None:
        period = 1.0 / max(1, self.fps)
        if cv2 is None:
            self._stop.wait()  # ไม่มี OpenCV: ไม่มีภาพ connected=False ตลอด
            return
        try:
            if self.source == "sim":
                while not self._stop.is_set():
                    jpeg = _encode(_sim_frame(time.monotonic()))
                    if jpeg:
                        self._publish(jpeg)
                    self._stop.wait(period)
                return
            while not self._stop.is_set():
                self._capture_loop(period)
                self._set_disconnected()
                self._stop.wait(RETRY_S)
        except Exception:
            self._set_disconnected()
        finally:
            self.connected = False

    def _capture_loop(self, period: float) -> None:
        cap = None
        try:
            cap = cv2.VideoCapture(self.device)
            if not cap.isOpened():
                return
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    return
                jpeg = _encode(frame)
                if jpeg:
                    self._publish(jpeg)
                self._stop.wait(period / 2)
        except Exception:
            return
        finally:
            if cap is not None:
                cap.release()

    def mjpeg_chunks(self) -> Iterator[bytes]:
        """multipart/x-mixed-replace (boundary=frame) — ส่งภาพล่าสุดซ้ำทุก 1 วินาทีถ้าไม่มีภาพใหม่
        เพื่อให้เซิร์ฟเวอร์ตรวจเจอเมื่อไคลเอนต์หลุด"""
        seen = -1
        while not self._stop.is_set():
            with self._cond:
                if self._seq == seen:
                    self._cond.wait(timeout=1.0)
                jpeg = self.latest_jpeg if self.connected or self.latest_jpeg else None
                seen = self._seq
            if self._stop.is_set():
                return
            data = jpeg if (jpeg and self.connected) else self._nosignal
            yield (
                b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                + str(len(data)).encode()
                + b"\r\n\r\n"
                + data
                + b"\r\n"
            )
