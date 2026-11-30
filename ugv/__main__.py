import uvicorn

from ugv.app import create_app
from ugv.config import get_settings
from ugv.netutil import local_ip


def main() -> None:
    s = get_settings()
    ip = local_ip()
    bar = "=" * 56
    print(f"\n{bar}\n  เปิดหน้าควบคุมจากมือถือ/คอมในวง WiFi เดียวกัน:\n\n      http://{ip}:{s.port}\n\n"
          f"  บนเครื่องนี้: http://localhost:{s.port}\n  โหมดจำลอง: {'เปิด' if s.simulation else 'ปิด (ใช้ของจริง)'}\n{bar}\n", flush=True)
    # timeout_graceful_shutdown: Ctrl+C ต้องปิดได้แม้เบราว์เซอร์ยังเปิดสตรีมวิดีโอ/WebSocket ค้างอยู่
    uvicorn.run(create_app(s), host=s.host, port=s.port, log_level="info", timeout_graceful_shutdown=3)


if __name__ == "__main__":
    main()
