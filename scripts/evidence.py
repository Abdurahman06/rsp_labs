"""Helpers for acceptance scripts: run REAL commands, keep their output as evidence,
render saved output to PNG for the report. Nothing here invents results."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import textwrap
import time

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs" / "evidence"


def load_env() -> dict:
    config = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            config[key.strip()] = value.strip()
    return config


CONFIG = load_env()
API_ROOT = f"http://127.0.0.1:{CONFIG.get('HTTP_PORT', '8086')}"
SECRETS = [v for k, v in CONFIG.items() if k in ("DB_PASSWORD", "JWT_SECRET", "ADMIN_PASSWORD") and v]


class Recorder:
    def __init__(self, name: str):
        self.name, self.records = name, []

    def _redact(self, text: str) -> str:
        for secret in SECRETS:
            text = text.replace(secret, "[REDACTED]")
        return text

    def run(self, label, args, expected_exit=0, timeout=300, show=None, env=None):
        result = subprocess.run(args, cwd=ROOT, text=True, encoding="utf-8", errors="replace",
                                capture_output=True, timeout=timeout,
                                env=dict(os.environ, **(env or {})))
        output = self._redact(result.stdout + result.stderr)
        self.records.append({"check": label, "command": self._redact(show or shlex.join(args)),
                             "exit_code": result.returncode, "output": output})
        print(f"{label}: exit {result.returncode}", flush=True)
        if expected_exit is not None and result.returncode != expected_exit:
            raise AssertionError(f"{label}\n{output}")
        return output

    def compose(self, label, *args, **kw):
        return self.run(label, ["docker", "compose", *args], **kw)

    def http(self, label, method, path, body=None, raw=None, token=None, expected=None,
             code=None, content_type="application/json", token_name="TOKEN", auth_header=None):
        """Execute curl -i and return (status, headers, json_body)."""
        args = ["curl", "-s", "-i", "-X", method, API_ROOT + path]
        url = "$API" + path.removeprefix("/api/v1") if path.startswith("/api/v1") else "$HOST" + path
        shown = f'curl -s -i -X {method} "{url}"'
        if auth_header:
            args += ["-H", f"Authorization: {auth_header}"]
            shown += f' -H "Authorization: {auth_header}"'
        elif token:
            args += ["-H", f"Authorization: Bearer {token}"]
            shown += f' -H "Authorization: Bearer ${token_name}"'
        data = raw if raw is not None else (json.dumps(body, ensure_ascii=False) if body is not None else None)
        if data is not None:
            args += ["-H", f"Content-Type: {content_type}", "--data-binary", data]
            shown += f""" -H "Content-Type: {content_type}" -d '{data}'"""
        result = subprocess.run(args, text=True, encoding="utf-8", capture_output=True, timeout=30)
        head, _, text = result.stdout.replace("\r\n", "\n").partition("\n\n")
        status = int(head.split()[1])
        headers = dict(line.split(": ", 1) for line in head.splitlines()[1:] if ": " in line)
        parsed = json.loads(text) if text.strip() else None
        pretty = json.dumps(parsed, ensure_ascii=False, indent=2) if parsed is not None else ""
        kept = [line for line in head.splitlines()
                if line.startswith("HTTP/") or line.split(":")[0] in ("X-Request-ID", "Location", "WWW-Authenticate", "Allow")]
        self.records.append({"check": label, "command": self._redact(shown), "exit_code": result.returncode,
                             "output": self._redact("\n".join(kept) + ("\n\n" + pretty if pretty else ""))})
        print(f"{label}: HTTP {status}", flush=True)
        if expected is not None and status != expected:
            raise AssertionError(f"{label}: expected {expected}, got {status}\n{text}")
        if code is not None and (parsed or {}).get("error", {}).get("code") != code:
            raise AssertionError(f"{label}: expected {code}\n{text}")
        return status, headers, parsed

    def note(self, label, command, output):
        self.records.append({"check": label, "command": command, "exit_code": 0, "output": self._redact(output)})

    def wait_health(self, expected=200, path="/health", timeout=90):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
                                     API_ROOT + path], capture_output=True, text=True)
            if result.stdout.strip() == str(expected):
                return
            time.sleep(1)
        raise AssertionError(f"{path} did not return {expected} within {timeout}s")

    def save(self):
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        (EVIDENCE / f"{self.name}.json").write_text(
            json.dumps(self.records, ensure_ascii=False, indent=2), encoding="utf-8")


FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"


def render(records, checks, out_name, title, width=118, max_lines=None):
    """Draw saved command output as a terminal-like PNG (a rendering of the log, not a photo)."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(FONT, 16) if Path(FONT).exists() else ImageFont.load_default()
    lines = [(title, "#7fd1ff"), ("", None)]
    for record in records:
        if record["check"] not in checks:
            continue
        lines.append(("# " + record["check"], "#9be39b"))
        for chunk in textwrap.wrap("$ " + record["command"], width, break_on_hyphens=False) or [""]:
            lines.append((chunk, "#ffd27f"))
        body = record["output"].rstrip().splitlines()
        if max_lines and len(body) > max_lines:
            body = body[:max_lines] + [f"... ({len(body) - max_lines} more lines in docs/evidence)"]
        for line in body:
            for chunk in textwrap.wrap(line, width, replace_whitespace=False, drop_whitespace=False) or [""]:
                lines.append((chunk, "#e2edf7"))
        lines.append(("", None))
    image = Image.new("RGB", (16 + width * 10 + 16, 24 + 21 * len(lines)), "#101820")
    draw = ImageDraw.Draw(image)
    for index, (line, color) in enumerate(lines):
        if line:
            draw.text((16, 12 + index * 21), line, font=font, fill=color)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    image.save(EVIDENCE / f"{out_name}.png")
    return f"evidence/{out_name}.png"


def find_log_lines(log_text: str, request_id: str, context: int = 12) -> str:
    """Log lines with the request id plus the following traceback lines."""
    lines = log_text.splitlines()
    picked = []
    for index, line in enumerate(lines):
        if request_id in line:
            picked.append(line)
            for extra in lines[index + 1:index + 1 + context]:
                if re.match(r"^\S+\s+\| \d{4}-\d\d-\d\d", extra):
                    break
                picked.append(extra)
    return "\n".join(picked)
