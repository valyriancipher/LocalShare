# LocalShare

Instant Wi-Fi file and text transfer between your PC and any phone or tablet on the same network—**100% local, zero cloud, zero external dependencies**.

Built by **Valyriancipher**.

## Features
- **Scan & Connect**: Displays a scannable QR code and local URL right in the desktop app.
- **Phone → PC Uploads**: Pick photos, videos, PDFs, or any files on your phone and beam them straight to your chosen PC folder.
- **PC → Phone Downloads**: Add files on your PC and download them on your phone at full LAN speed.
- **Two-Way Text & Link Beam**: Share URLs, notes, or code snippets instantly between devices.
- **Optional 4-Digit PIN**: Protect transfers when connected to shared Wi-Fi networks.
- **Zero Pip Installs**: Uses only Python's standard library + a built-in pure-Python QR code encoder.

## Quick Start
```bash
python localshare.py
```

## Build Standalone Windows `.exe`
```bat
pip install pyinstaller
build_exe.bat
```

## License
MIT License — see `LICENSE`.
