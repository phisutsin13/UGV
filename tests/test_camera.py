import time

from ugv.camera import CameraStream


def wait_for(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_sim_produces_jpeg():
    c = CameraStream("sim")
    c.start()
    try:
        assert wait_for(lambda: c.latest_jpeg is not None)
        assert c.connected and c.latest_jpeg[:2] == b"\xff\xd8"
    finally:
        c.stop()


def test_bad_url_is_disconnected_not_crash():
    c = CameraStream("http://127.0.0.1:9/video")
    c.start()
    try:
        time.sleep(0.5)
        assert c.connected is False and c.latest_jpeg is None
    finally:
        c.stop()


def test_mjpeg_chunks_format_and_stops():
    c = CameraStream("sim")
    c.start()
    try:
        assert wait_for(lambda: c.latest_jpeg is not None)
        it = c.mjpeg_chunks()
        chunk = next(it)
        assert chunk.startswith(b"--frame\r\nContent-Type: image/jpeg\r\n") and b"\xff\xd8" in chunk
    finally:
        c.stop()
    assert list(it) == []  # หลัง stop generator จบเอง


def test_nosignal_chunk_when_no_frames():
    c = CameraStream("http://127.0.0.1:9/video")
    c.start()
    try:
        chunk = next(c.mjpeg_chunks())
        assert b"\xff\xd8" in chunk  # ภาพ "ไม่มีสัญญาณ" ไว้ให้ตรวจจับการตัดการเชื่อมต่อของไคลเอนต์
    finally:
        c.stop()


def test_stop_without_start_is_safe():
    CameraStream("sim").stop()


def test_digit_source_is_webcam_index():
    assert CameraStream("0").device == 0
    assert CameraStream("http://x/video").device == "http://x/video"


def test_works_without_opencv(monkeypatch):
    """เครื่องที่ลง OpenCV ไม่ได้ (เช่น Termux) → กล้องขึ้น 'ไม่เชื่อมต่อ' แต่โปรแกรมไม่ล้ม"""
    import ugv.camera as cam

    monkeypatch.setattr(cam, "cv2", None)
    monkeypatch.setattr(cam, "np", None)
    c = cam.CameraStream("sim")
    c.start()
    try:
        time.sleep(0.2)
        assert c.connected is False
        assert b"\xff\xd8" in next(c.mjpeg_chunks())
    finally:
        c.stop()
