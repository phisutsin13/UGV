#!/usr/bin/env bash
# รันโปรแกรมควบคุมรถ UGV (Mac/Linux/Termux) ครั้งแรกสร้าง venv + ติดตั้งให้เอง ล้มแล้วเริ่มใหม่เอง
cd "$(dirname "$0")" || exit 1

PY="${PYTHON:-python3}"
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
  echo "ต้องใช้ Python 3.11 ขึ้นไป — ดาวน์โหลดที่ https://www.python.org/downloads/" >&2
  exit 1
fi

[ -d .venv ] || "$PY" -m venv .venv || exit 1
# shellcheck disable=SC1091
. .venv/bin/activate

if [ ! -f .venv/.installed ] || [ pyproject.toml -nt .venv/.installed ]; then
  echo ">> ติดตั้งแพ็กเกจ (ครั้งแรกใช้เวลาสักครู่)..."
  pip install --upgrade pip >/dev/null 2>&1
  pip install -e . || { echo "ติดตั้งไม่สำเร็จ" >&2; exit 1; }
  touch .venv/.installed
fi

if [ ! -f .env ]; then
  cp .env.example .env
  echo ">> สร้างไฟล์ .env จาก .env.example แล้ว (เริ่มต้นเป็นโหมดจำลอง) แก้ค่าของคุณได้ที่ .env"
fi

while true; do
  python -m ugv
  code=$?
  if [ "$code" -eq 0 ] || [ "$code" -eq 130 ] || [ "$code" -eq 143 ]; then break; fi
  echo ">> โปรแกรมหยุดผิดปกติ (รหัส $code) เริ่มใหม่ใน 3 วินาที (Ctrl+C เพื่อเลิก)"
  sleep 3
done
