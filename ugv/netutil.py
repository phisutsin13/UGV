import socket


def local_ip() -> str:
    """IP ของเครื่องนี้ในวง WiFi ปัจจุบัน (ไม่ได้ส่งข้อมูลออกจริง)"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()
