"""LocalShare — Instant Wi-Fi File & Text Transfer by Valyriancipher.

Run on Windows/macOS/Linux with Python 3.8–3.14+ (zero external dependencies).
Scan the QR code from any phone on the same Wi-Fi to send and receive files
and text snippets at full local network speed.
"""

from __future__ import annotations

import json
import mimetypes
import re
import secrets
import socket
import threading
import tkinter as tk
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import parse_qs, quote, unquote, urlparse

from qr_gen import make_qr_matrix

APP_TITLE = "LocalShare — Wi-Fi File & Text Transfer"
DEFAULT_PORT = 8765


def get_local_ip() -> str:
    """Detect the active LAN IP address without making external requests."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.168.1.1", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{num_bytes} B"


def parse_multipart_files(content_type: str, body: bytes) -> list[tuple[str, bytes]]:
    """Python 3.13/3.14-safe multipart/form-data file extractor (zero external deps)."""
    m = re.search(r'boundary=(?:"([^"]+)"|([^;\s]+))', content_type)
    if not m:
        return []
    boundary = (m.group(1) or m.group(2)).encode("latin-1")
    delimiter = b"--" + boundary
    parts = body.split(delimiter)
    files: list[tuple[str, bytes]] = []
    for part in parts[1:]:
        if part.startswith(b"--"):
            break
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        header_end = part.find(b"\r\n\r\n")
        if header_end == -1:
            continue
        headers_raw = part[:header_end].decode("utf-8", errors="replace")
        file_data = part[header_end + 4:]
        fn_match = re.search(r'filename="([^"]+)"', headers_raw)
        if fn_match:
            filename = Path(fn_match.group(1)).name
            if filename:
                files.append((filename, file_data))
    return files


class ShareState:
    def __init__(self, receive_dir: Path) -> None:
        self.receive_dir = receive_dir
        self.shared_files: dict[str, Path] = {}
        self.snippets: list[dict[str, str]] = []
        self.pin_enabled = False
        self.pin_code = f"{secrets.randbelow(9000) + 1000}"
        self.lock = threading.Lock()
        self.on_event = None

    def log(self, message: str) -> None:
        if self.on_event:
            self.on_event(message)

    def add_shared_file(self, path: Path) -> str:
        with self.lock:
            token = secrets.token_hex(6)
            self.shared_files[token] = path
        self.log(f"Shared file ready: {path.name} ({format_size(path.stat().st_size)})")
        return token

    def remove_shared_file(self, token: str) -> None:
        with self.lock:
            removed = self.shared_files.pop(token, None)
        if removed:
            self.log(f"Removed from share list: {removed.name}")

    def add_snippet(self, text: str, sender: str = "PC") -> None:
        text = text.strip()
        if not text:
            return
        with self.lock:
            self.snippets.insert(
                0,
                {
                    "id": secrets.token_hex(4),
                    "sender": sender,
                    "time": datetime.now().strftime("%H:%M:%S"),
                    "text": text,
                },
            )
            self.snippets = self.snippets[:50]
        self.log(f"Text beamed from {sender}: {text[:50]}{'...' if len(text) > 50 else ''}")


MOBILE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>LocalShare — Wi-Fi Transfer</title>
<style>
  :root {
    --bg: #0f1117; --card: #181c26; --border: #282e3d;
    --accent: #6366f1; --accent-hover: #818cf8; --text: #f1f5f9;
    --muted: #94a3b8; --ok: #22c55e; --danger: #ef4444;
  }
  * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  body { margin: 0; background: var(--bg); color: var(--text); padding: 16px; }
  .wrap { max-width: 640px; margin: 0 auto; }
  header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
  h1 { font-size: 1.35rem; margin: 0; }
  .badge { font-size: 0.75rem; background: #1e293b; color: #a5b4fc; padding: 4px 10px; border-radius: 99px; border: 1px solid var(--border); }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 16px; margin-bottom: 14px; }
  .card h2 { font-size: 1rem; margin: 0 0 10px 0; color: #cbd5e1; }
  .drop { display: block; border: 2px dashed #3b4459; border-radius: 12px; padding: 20px; text-align: center; cursor: pointer; transition: .15s; }
  .drop:hover { border-color: var(--accent); background: rgba(99,102,241,.07); }
  input[type=file] { display: none; }
  textarea, input[type=password] {
    width: 100%; background: #0d1017; color: var(--text); border: 1px solid var(--border);
    border-radius: 10px; padding: 10px; font-size: 0.95rem; resize: vertical;
  }
  button, .btn {
    display: inline-block; background: var(--accent); color: #fff; border: none;
    padding: 10px 16px; border-radius: 10px; font-weight: 600; cursor: pointer;
    text-decoration: none; font-size: 0.9rem;
  }
  button:hover, .btn:hover { background: var(--accent-hover); }
  .btn-sm { padding: 6px 12px; font-size: 0.82rem; }
  .row { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 10px 0; border-bottom: 1px solid var(--border); }
  .row:last-child { border-bottom: none; }
  .meta { font-size: 0.8rem; color: var(--muted); }
  .snippet { background: #111520; border: 1px solid var(--border); border-radius: 10px; padding: 10px; margin-top: 8px; }
  .snippet pre { margin: 6px 0 0 0; white-space: pre-wrap; word-break: break-word; font-family: inherit; }
  .status { margin-top: 10px; font-size: 0.88rem; color: var(--ok); min-height: 1.2em; }
  .pin-bar { display: flex; gap: 8px; margin-bottom: 12px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>LocalShare</h1>
    <span class="badge">Local Wi-Fi · Zero Cloud</span>
  </header>

  <div id="pinCard" class="card" style="display:none;">
    <h2>PIN Required</h2>
    <div class="pin-bar">
      <input id="pinInput" type="password" inputmode="numeric" maxlength="4" placeholder="Enter 4-digit PIN shown on PC">
      <button onclick="savePin()">Unlock</button>
    </div>
  </div>

  <div class="card">
    <h2>Send Files to PC</h2>
    <label class="drop" for="fileInput">
      <div><strong>Tap to choose files</strong> (photos, videos, PDFs, anything)</div>
      <div class="meta" style="margin-top:6px;">Transfers directly over your Wi-Fi</div>
    </label>
    <input id="fileInput" type="file" multiple onchange="uploadFiles(this.files)">
    <div id="uploadStatus" class="status"></div>
  </div>

  <div class="card">
    <h2>Beam Text / Links</h2>
    <textarea id="snippetText" rows="3" placeholder="Paste a link, note, or code to send to PC..."></textarea>
    <div style="margin-top:10px; display:flex; justify-content:space-between; align-items:center;">
      <button onclick="sendSnippet()">Send Text</button>
      <span id="snippetStatus" class="meta"></span>
    </div>
    <div id="snippetList"></div>
  </div>

  <div class="card">
    <div style="display:flex; justify-content:space-between; align-items:center;">
      <h2 style="margin:0;">Files Shared from PC</h2>
      <button class="btn-sm" onclick="refreshData()">Refresh</button>
    </div>
    <div id="fileList" style="margin-top:8px;"></div>
  </div>
</div>

<script>
let PIN = localStorage.getItem('localshare_pin') || '';

function headers() {
  return PIN ? { 'X-LocalShare-PIN': PIN } : {};
}

function savePin() {
  PIN = document.getElementById('pinInput').value.trim();
  localStorage.setItem('localshare_pin', PIN);
  refreshData();
}

async function refreshData() {
  const res = await fetch('/api/state', { headers: headers() });
  if (res.status === 401) {
    document.getElementById('pinCard').style.display = 'block';
    return;
  }
  document.getElementById('pinCard').style.display = 'none';
  const data = await res.json();

  const fileList = document.getElementById('fileList');
  if (!data.files.length) {
    fileList.innerHTML = '<div class="meta">No files shared from PC yet. Add files in the LocalShare desktop window.</div>';
  } else {
    fileList.innerHTML = data.files.map(f => `
      <div class="row">
        <div>
          <div><strong>${escapeHtml(f.name)}</strong></div>
          <div class="meta">${escapeHtml(f.size)}</div>
        </div>
        <a class="btn btn-sm" href="/download/${encodeURIComponent(f.token)}?pin=${encodeURIComponent(PIN)}">Download</a>
      </div>
    `).join('');
  }

  const snippetList = document.getElementById('snippetList');
  snippetList.innerHTML = data.snippets.map(s => `
    <div class="snippet">
      <div style="display:flex; justify-content:space-between; align-items:center;">
        <span class="meta">${escapeHtml(s.sender)} · ${escapeHtml(s.time)}</span>
        <button class="btn-sm" onclick='copyText(${JSON.stringify(s.text)})'>Copy</button>
      </div>
      <pre>${escapeHtml(s.text)}</pre>
    </div>
  `).join('');
}

async function uploadFiles(files) {
  if (!files || !files.length) return;
  const status = document.getElementById('uploadStatus');
  status.style.color = '#a5b4fc';
  status.textContent = `Uploading ${files.length} file(s)...`;
  const form = new FormData();
  for (const f of files) form.append('file', f);
  try {
    const res = await fetch('/api/upload', { method: 'POST', headers: headers(), body: form });
    if (res.status === 401) {
      document.getElementById('pinCard').style.display = 'block';
      status.style.color = '#ef4444';
      status.textContent = 'Enter PIN first.';
      return;
    }
    const data = await res.json();
    status.style.color = '#22c55e';
    status.textContent = `Sent ${data.saved.length} file(s) to PC!`;
    document.getElementById('fileInput').value = '';
  } catch (e) {
    status.style.color = '#ef4444';
    status.textContent = 'Upload failed: ' + e;
  }
}

async function sendSnippet() {
  const box = document.getElementById('snippetText');
  const text = box.value.trim();
  if (!text) return;
  const res = await fetch('/api/snippet', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...headers() },
    body: JSON.stringify({ text, sender: 'Phone' })
  });
  if (res.ok) {
    box.value = '';
    document.getElementById('snippetStatus').textContent = 'Sent!';
    refreshData();
  }
}

function copyText(txt) {
  navigator.clipboard.writeText(txt).catch(() => {});
}

function escapeHtml(str) {
  return String(str).replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
}

refreshData();
setInterval(refreshData, 4000);
</script>
</body>
</html>
"""


def make_handler(state: ShareState):
    class LocalShareHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def _check_pin(self, query_pin: str = "") -> bool:
            if not state.pin_enabled:
                return True
            hdr = self.headers.get("X-LocalShare-PIN", "")
            return hdr == state.pin_code or query_pin == state.pin_code

        def _send_json(self, obj: dict, status: int = 200) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            pin = qs.get("pin", [""])[0]

            if parsed.path == "/":
                raw = MOBILE_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if parsed.path == "/api/state":
                if not self._check_pin(pin):
                    self._send_json({"error": "PIN required"}, 401)
                    return
                with state.lock:
                    files = []
                    for tok, p in list(state.shared_files.items()):
                        if p.exists():
                            files.append({"token": tok, "name": p.name, "size": format_size(p.stat().st_size)})
                    snippets = list(state.snippets)
                self._send_json({"files": files, "snippets": snippets})
                return

            if parsed.path.startswith("/download/"):
                if not self._check_pin(pin):
                    self.send_error(HTTPStatus.UNAUTHORIZED, "Invalid PIN")
                    return
                token = unquote(parsed.path[len("/download/"):])
                with state.lock:
                    path = state.shared_files.get(token)
                if not path or not path.exists():
                    self.send_error(HTTPStatus.NOT_FOUND, "File not found")
                    return
                ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
                size = path.stat().st_size
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(path.name)}")
                self.send_header("Content-Length", str(size))
                self.end_headers()
                with path.open("rb") as fh:
                    while chunk := fh.read(65536):
                        self.wfile.write(chunk)
                state.log(f"Downloaded by device: {path.name}")
                return

            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if not self._check_pin():
                self._send_json({"error": "PIN required"}, 401)
                return

            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)

            if parsed.path == "/api/snippet":
                data = json.loads(body.decode("utf-8"))
                state.add_snippet(data.get("text", ""), sender=data.get("sender", "Phone"))
                self._send_json({"ok": True})
                return

            if parsed.path == "/api/upload":
                ctype = self.headers.get("Content-Type", "")
                uploaded = parse_multipart_files(ctype, body)
                saved = []
                state.receive_dir.mkdir(parents=True, exist_ok=True)
                for filename, file_bytes in uploaded:
                    dest = state.receive_dir / filename
                    counter = 1
                    while dest.exists():
                        dest = state.receive_dir / f"{dest.stem} ({counter}){dest.suffix}"
                        counter += 1
                    dest.write_bytes(file_bytes)
                    saved.append(dest.name)
                    state.log(f"Received from phone: {dest.name} ({format_size(len(file_bytes))})")
                self._send_json({"ok": True, "saved": saved})
                return

            self.send_error(HTTPStatus.NOT_FOUND)

    return LocalShareHandler


class LocalShareApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("920x620")
        self.root.configure(bg="#0f1117")

        default_rx = Path.home() / "Downloads" / "LocalShare"
        self.state = ShareState(default_rx)
        self.state.on_event = self._threadsafe_log

        self.server: ThreadingHTTPServer | None = None
        self.ip = get_local_ip()
        self.port = DEFAULT_PORT
        self.url = f"http://{self.ip}:{self.port}"
        self.token_order: list[str] = []

        self._build_ui()
        self._start_server()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#0f1117")
        style.configure("Card.TFrame", background="#181c26")
        style.configure("TLabel", background="#0f1117", foreground="#f1f5f9", font=("Segoe UI", 10))
        style.configure("Card.TLabel", background="#181c26", foreground="#f1f5f9", font=("Segoe UI", 10))
        style.configure("Title.TLabel", background="#0f1117", foreground="#f8fafc", font=("Segoe UI", 16, "bold"))
        style.configure("Accent.TButton", background="#6366f1", foreground="#ffffff", font=("Segoe UI", 10, "bold"), padding=6)
        style.map("Accent.TButton", background=[("active", "#818cf8")])

        top = ttk.Frame(self.root, padding=(18, 14))
        top.pack(fill="x")
        ttk.Label(top, text="LocalShare", style="Title.TLabel").pack(side="left")
        ttk.Label(top, text="Instant Wi-Fi File & Text Transfer · by Valyriancipher", foreground="#94a3b8").pack(side="left", padx=12)

        body = ttk.Frame(self.root, padding=(18, 0, 18, 16))
        body.pack(fill="both", expand=True)

        left = ttk.Frame(body, style="Card.TFrame", padding=14)
        left.pack(side="left", fill="y", padx=(0, 14))

        ttk.Label(left, text="1. Scan with Phone Camera", style="Card.TLabel", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.qr_canvas = tk.Canvas(left, width=220, height=220, bg="#ffffff", highlightthickness=0)
        self.qr_canvas.pack(pady=10)

        self.url_var = tk.StringVar(value=self.url)
        url_lbl = tk.Entry(left, textvariable=self.url_var, readonlybackground="#0f1117", fg="#a5b4fc", relief="flat", font=("Consolas", 10), justify="center", width=28, state="readonly")
        url_lbl.pack(pady=(0, 8))

        ttk.Button(left, text="Copy URL", style="Accent.TButton", command=self._copy_url).pack(fill="x", pady=(0, 10))

        self.pin_var = tk.BooleanVar(value=False)
        pin_chk = tk.Checkbutton(
            left, text=f"Require PIN ({self.state.pin_code})", variable=self.pin_var,
            command=self._toggle_pin, bg="#181c26", fg="#f1f5f9", selectcolor="#0f1117",
            activebackground="#181c26", activeforeground="#ffffff", font=("Segoe UI", 9)
        )
        pin_chk.pack(anchor="w", pady=(4, 10))

        ttk.Label(left, text="Save Received Files To:", style="Card.TLabel", foreground="#94a3b8").pack(anchor="w")
        self.rx_lbl = ttk.Label(left, text=str(self.state.receive_dir), style="Card.TLabel", wraplength=215, font=("Segoe UI", 8))
        self.rx_lbl.pack(anchor="w", pady=(2, 6))
        ttk.Button(left, text="Change Folder", command=self._choose_rx_dir).pack(fill="x")

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)

        files_card = ttk.Frame(right, style="Card.TFrame", padding=12)
        files_card.pack(fill="both", expand=True, pady=(0, 10))

        fhdr = ttk.Frame(files_card, style="Card.TFrame")
        fhdr.pack(fill="x")
        ttk.Label(fhdr, text="Files Shared to Phone", style="Card.TLabel", font=("Segoe UI", 11, "bold")).pack(side="left")
        ttk.Button(fhdr, text="+ Add Files", style="Accent.TButton", command=self._add_files).pack(side="right")
        ttk.Button(fhdr, text="Remove", command=self._remove_selected).pack(side="right", padx=6)

        self.file_list = tk.Listbox(files_card, bg="#0f1117", fg="#f1f5f9", selectbackground="#4f46e5", relief="flat", height=6, font=("Segoe UI", 9))
        self.file_list.pack(fill="both", expand=True, pady=(8, 0))

        txt_card = ttk.Frame(right, style="Card.TFrame", padding=12)
        txt_card.pack(fill="x", pady=(0, 10))
        ttk.Label(txt_card, text="Beam Text / Link to Phone", style="Card.TLabel", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        trow = ttk.Frame(txt_card, style="Card.TFrame")
        trow.pack(fill="x", pady=(6, 0))
        self.snippet_entry = tk.Entry(trow, bg="#0f1117", fg="#f1f5f9", insertbackground="#ffffff", relief="flat", font=("Segoe UI", 10))
        self.snippet_entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        self.snippet_entry.bind("<Return>", lambda _e: self._send_snippet())
        ttk.Button(trow, text="Beam", style="Accent.TButton", command=self._send_snippet).pack(side="right")

        log_card = ttk.Frame(right, style="Card.TFrame", padding=12)
        log_card.pack(fill="both", expand=True)
        ttk.Label(log_card, text="Activity Log", style="Card.TLabel", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.log_box = tk.Text(log_card, bg="#0f1117", fg="#94a3b8", relief="flat", height=6, font=("Consolas", 9), state="disabled")
        self.log_box.pack(fill="both", expand=True, pady=(6, 0))

    def _draw_qr(self, text: str) -> None:
        self.qr_canvas.delete("all")
        matrix = make_qr_matrix(text)
        n = len(matrix)
        scale = 220 / n
        for r, row in enumerate(matrix):
            for c, val in enumerate(row):
                if val:
                    x0, y0 = c * scale, r * scale
                    self.qr_canvas.create_rectangle(x0, y0, x0 + scale, y0 + scale, fill="#0f1117", outline="")

    def _start_server(self) -> None:
        handler_cls = make_handler(self.state)
        for port in range(DEFAULT_PORT, DEFAULT_PORT + 20):
            try:
                self.server = ThreadingHTTPServer(("0.0.0.0", port), handler_cls)
                self.port = port
                break
            except OSError:
                continue
        if not self.server:
            messagebox.showerror("LocalShare", "Could not bind to a local port.")
            return
        self.url = f"http://{self.ip}:{self.port}"
        self.url_var.set(self.url)
        self._draw_qr(self.url)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self._append_log(f"Server running at {self.url} (same Wi-Fi required)")

    def _toggle_pin(self) -> None:
        self.state.pin_enabled = self.pin_var.get()
        self._append_log(f"PIN protection {'enabled' if self.state.pin_enabled else 'disabled'}.")

    def _copy_url(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.url)
        self._append_log("Copied URL to clipboard.")

    def _choose_rx_dir(self) -> None:
        chosen = filedialog.askdirectory(initialdir=str(self.state.receive_dir))
        if chosen:
            self.state.receive_dir = Path(chosen)
            self.rx_lbl.configure(text=chosen)
            self._append_log(f"Receive folder set to: {chosen}")

    def _add_files(self) -> None:
        paths = filedialog.askopenfilenames(title="Select files to share")
        for p_str in paths:
            p = Path(p_str)
            tok = self.state.add_shared_file(p)
            self.token_order.append(tok)
            self.file_list.insert("end", f"{p.name}  ({format_size(p.stat().st_size)})")

    def _remove_selected(self) -> None:
        sel = self.file_list.curselection()
        if not sel:
            return
        idx = sel[0]
        tok = self.token_order.pop(idx)
        self.state.remove_shared_file(tok)
        self.file_list.delete(idx)

    def _send_snippet(self) -> None:
        txt = self.snippet_entry.get().strip()
        if txt:
            self.state.add_snippet(txt, sender="PC")
            self.snippet_entry.delete(0, "end")

    def _threadsafe_log(self, msg: str) -> None:
        self.root.after(0, lambda: self._append_log(msg))

    def _append_log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{ts}] {msg}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _on_close(self) -> None:
        if self.server:
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    LocalShareApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
