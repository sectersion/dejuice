# Graphics stack - SANITIZED, own sandbox only

## Display
- DISPLAY=:1, Xtigervnc :1 1280x728 depth 24, no auth
- fluxbox WM, vncconfig, xstartup from /opt/xstartup
- websockify 6080 to 5901, socat unix vnc.sock to TCP 5901
- audio: pulseaudio null sink virtual_speaker plus parec to audio.sock

## How to get raw desktop
- graphics container already runs fluxbox desktop
- from python run: DISPLAY=:1 xterm, fluxbox handles window
- VNC_DATA pointer and key frames go to focused window
- no extra exploit needed, just launch X client to :1
