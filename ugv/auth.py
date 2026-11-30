"""รหัสผ่านเปิดหน้าเว็บ: cookie เซ็นด้วย HMAC อายุ 30 วัน + จำกัดการเดารหัส"""
import hashlib
import hmac
import time

COOKIE = "session"
MAX_AGE_S = 30 * 86400
MAX_FAILS = 5
FAIL_WINDOW_S = 60.0


class Auth:
    def __init__(self, password: str) -> None:
        self.password = password
        self.enabled = bool(password)
        self._key = hashlib.sha256(b"ugv-session:" + password.encode()).digest()
        self._fails: dict[str, list[float]] = {}

    def _sign(self, exp: str) -> str:
        return hmac.new(self._key, exp.encode(), hashlib.sha256).hexdigest()

    def make_token(self, now: float | None = None) -> str:
        exp = str(int((time.time() if now is None else now) + MAX_AGE_S))
        return f"{exp}.{self._sign(exp)}"

    def verify_token(self, token: str | None, now: float | None = None) -> bool:
        if not self.enabled:
            return True
        if not token or "." not in token:
            return False
        exp, _, sig = token.partition(".")
        if not exp.isdigit() or not hmac.compare_digest(sig, self._sign(exp)):
            return False
        return int(exp) > (time.time() if now is None else now)

    def check_password(self, candidate: str) -> bool:
        return self.enabled and hmac.compare_digest(
            hashlib.sha256(candidate.encode()).digest(), hashlib.sha256(self.password.encode()).digest()
        )

    def blocked(self, key: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        recent = [t for t in self._fails.get(key, []) if now - t < FAIL_WINDOW_S]
        self._fails[key] = recent
        return len(recent) >= MAX_FAILS

    def record_failure(self, key: str, now: float | None = None) -> None:
        self._fails.setdefault(key, []).append(time.time() if now is None else now)

    def clear_failures(self, key: str) -> None:
        self._fails.pop(key, None)
