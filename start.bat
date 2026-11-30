@echo off
chcp 65001 >nul
rem รันโปรแกรมควบคุมรถ UGV (Windows) ครั้งแรกสร้าง venv + ติดตั้งให้เอง ล้มแล้วเริ่มใหม่เอง
cd /d "%~dp0"
rem ให้ Python ใช้ UTF-8 เสมอ ไม่งั้นพิมพ์ภาษาไทยลงไฟล์/log แล้วโปรแกรมล้ม (UnicodeEncodeError)
set "PYTHONUTF8=1"

set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" 2>nul
if errorlevel 1 (
  echo ต้องใช้ Python 3.11 ขึ้นไป - ดาวน์โหลดที่ https://www.python.org/downloads/
  echo ตอนติดตั้งให้ติ๊ก "Add python.exe to PATH"
  pause
  exit /b 1
)

if not exist .venv\Scripts\python.exe (
  %PY% -m venv .venv || (pause & exit /b 1)
)
call .venv\Scripts\activate.bat

if not exist .venv\.installed (
  echo ^>^> ติดตั้งแพ็กเกจ ^(ครั้งแรกใช้เวลาสักครู่^)...
  python -m pip install --upgrade pip >nul 2>nul
  pip install -e . || (echo ติดตั้งไม่สำเร็จ & pause & exit /b 1)
  echo done> .venv\.installed
)

if not exist .env (
  copy .env.example .env >nul
  echo ^>^> สร้างไฟล์ .env จาก .env.example แล้ว ^(เริ่มต้นเป็นโหมดจำลอง^) แก้ค่าของคุณได้ที่ .env
)

:loop
python -m ugv
if %errorlevel%==0 goto :eof
if %errorlevel%==-1073741510 goto :eof
echo ^>^> โปรแกรมหยุดผิดปกติ เริ่มใหม่ใน 3 วินาที ^(ปิดหน้าต่างเพื่อเลิก^)
timeout /t 3 /nobreak >nul
goto loop
