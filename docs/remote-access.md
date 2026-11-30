# เปิดจากที่ไหนก็ได้ + รหัสผ่าน + ไม่ให้หลุดง่าย

## 1. เปิดจากนอกบ้าน: Tailscale (แนะนำ ฟรี)

Tailscale ทำให้เครื่องของคุณเห็นกันเหมือนอยู่วงเดียวกัน ไม่ต้องตั้งเราเตอร์ ไม่เปิดสู่สาธารณะ
และเชื่อมตรงเครื่องถึงเครื่อง จึงหน่วงต่ำ

1. ติดตั้ง [Tailscale](https://tailscale.com/download) บน **คอมที่รันโปรแกรม** และบน **มือถือ/คอมที่จะเปิดดู**
2. ล็อกอินบัญชีเดียวกันทั้งสองเครื่อง
3. เปิดโปรแกรม (`start.sh`/`start.bat`) บนคอม
4. จากเครื่องที่เปิดดู ไปที่ `http://<ชื่อคอมใน Tailscale>:8000` (หรือ IP แบบ `100.x.y.z` ที่แอป Tailscale แสดง)

> ข้อควรรู้: รถกับคอมยังต้องอยู่ในวง WiFi/ฮอตสปอตเดียวกัน (Tailscale เชื่อมแค่เบราว์เซอร์ ↔ คอม)
> ถ้าคอมกับรถต่อฮอตสปอตมือถือและมือถือเครื่องนั้นเปิดดูเองด้วย 4G ไม่ได้ ให้ใช้เครื่องอื่นเปิดดูผ่าน Tailscale

## 2. ทางเลือกเสริม: Cloudflare Tunnel (เฉพาะเครื่องที่ลง Tailscale ไม่ได้)

ได้ลิงก์ `https://....trycloudflare.com` สาธารณะ **ใครได้ลิงก์ก็เข้าถึงหน้าสั่งรถได้** จึง:

- **ต้องตั้ง `UGV_PASSWORD` ใน `.env` ก่อนเสมอ** (ใช้รหัสยาวและไม่ซ้ำที่อื่น)
- ใช้เท่าที่จำเป็น ปิดทันทีเมื่อเลิกใช้ (Ctrl+C ที่ cloudflared)

ติดตั้ง [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/) แล้วรัน:

```bash
cloudflared tunnel --url http://localhost:8000
```

> โปรแกรมไม่มีโค้ดส่วนนี้ เป็นแค่คำแนะนำ — การจำกัดการเดารหัส (5 ครั้ง/นาที) นับรวมทุกคนที่มาทางอุโมงค์เดียวกัน

## 3. ห้ามใช้ port forwarding บนเราเตอร์

อย่าเปิดพอร์ต 8000 สู่อินเทอร์เน็ตตรงๆ — หน้านี้สั่งรถได้ และใช้ HTTP ไม่เข้ารหัส

## 4. รหัสผ่าน

ใส่ใน `.env`:

```
UGV_PASSWORD=รหัสของคุณ
```

- ว่าง = ไม่ถามรหัส (ใช้ได้เฉพาะวง LAN/ฮอตสปอตที่ไว้ใจ หรือผ่าน Tailscale)
- ตั้งรหัส = ต้องล็อกอินก่อนเห็นสถานะ/วิดีโอ/สั่งรถ (cookie อายุ 30 วัน) ลองผิด 5 ครั้งใน 1 นาทีจะถูกพักชั่วคราว
- เปลี่ยนรหัสแล้วทุกเครื่องต้องล็อกอินใหม่

## 5. ไม่หลุดง่าย

- ลูปของรถ เซ็นเซอร์ และกล้องอยู่บนคอม ผู้ชมหลุด/ปิดแท็บไม่กระทบ (ออโต้ยังวิ่งต่อ)
- เฉพาะคนที่กำลัง **ขับมือ** หลุด → รถหยุดใน ~1 วินาที (ตั้งใจให้เป็นแบบนี้)
- หน้าเว็บต่อ WebSocket ใหม่เองทุก 1 วินาที
- `start.sh`/`start.bat` เริ่มโปรแกรมใหม่เองถ้าล้ม

### ให้รันตอนเปิดเครื่อง

**Windows (Task Scheduler):** เปิด *Task Scheduler* → Create Task → Triggers: *At log on* → Actions: Start a program →
เลือก `start.bat` และตั้ง *Start in* เป็นโฟลเดอร์โปรเจกต์ หรือใช้คำสั่ง (แก้ path):

```bat
schtasks /create /tn "UGV" /sc onlogon /tr "\"C:\path\to\UGV\start.bat\""
```

**Linux (systemd):** สร้าง `/etc/systemd/system/ugv.service` (แก้ `User` และ path):

```ini
[Unit]
Description=UGV Control
After=network-online.target
Wants=network-online.target

[Service]
User=YOURUSER
WorkingDirectory=/home/YOURUSER/UGV
ExecStart=/home/YOURUSER/UGV/start.sh
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now ugv
```

**Mac:** ใช้ *System Settings → General → Login Items* เพิ่ม `start.sh` หรือเขียน launchd plist

### ปิดโหมด sleep ของคอม

- Windows: `powercfg /change standby-timeout-ac 0` (และตั้ง "เมื่อปิดฝาไม่ต้องทำอะไร" ถ้าเป็นโน้ตบุ๊ก)
- Mac: `caffeinate -i ./start.sh`
- Linux: `sudo systemctl mask sleep.target suspend.target`

### ตำแหน่งคอม

ถ้าทำได้ ต่อคอมด้วยสาย LAN กับเราเตอร์ และวางใกล้พื้นที่ที่รถวิ่งในระยะสัญญาณ WiFi
(กรณีใช้ฮอตสปอตมือถือ คอมต้องต่อ WiFi ฮอตสปอตเดียวกับรถ)
