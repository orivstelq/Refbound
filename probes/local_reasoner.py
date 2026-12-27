"""Private, checksum-pinned llama.cpp completions for development only."""

import json
import os
import secrets
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from typing import Any

from semantic_answers import MODEL, SERVER, checksum

from refbound.application import decode_json

QWEN35 = "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"
CONTEXT = 4096
OUTPUT = 384


@dataclass(frozen=True)
class Local:
    port: int
    key: str = field(repr=False)
    newer: bool

    def call(self, path: str, timeout: float, payload: object = None) -> dict[str, Any]:
        if timeout <= 0:
            raise TimeoutError("time budget exceeded")
        conn = HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            conn.request(
                "POST" if payload is not None else "GET",
                "/" + path,
                json.dumps(payload) if payload is not None else None,
                {"Content-Type": "application/json", "Authorization": "Bearer " + self.key},
            )
            with conn.getresponse() as response:
                if response.status != 200:
                    raise ConnectionError(f"local endpoint {path} returned {response.status}")
                data = response.read(1048577)
        finally:
            conn.close()
        if len(data) > 1048576:
            raise ValueError("oversize local response")
        result = decode_json(data.decode())
        if not isinstance(result, dict):
            raise ValueError("invalid local envelope")
        return result

    def generate(
        self, instruction: str, value: object, schema: object, *, budget: int = 0
    ) -> tuple[object, dict[str, int]]:
        if not 0 <= budget <= 256 or (budget and not self.newer):
            raise ValueError("unsupported budget")
        deadline = monotonic() + 90
        body = json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
        prompt = (
            f"<|im_start|>system\n{instruction}<|im_end|>\n"
            f"<|im_start|>user\n{body}<|im_end|>\n<|im_start|>assistant\n"
        )
        if self.newer:
            prompt += "<think>\n"
        n = len(
            self.call(
                "tokenize", deadline - monotonic(), {"content": prompt, "parse_special": True}
            )["tokens"]
        )
        if n + budget + OUTPUT + 32 > CONTEXT:
            raise ValueError("prompt exceeds context")
        opts = {"temperature": 0, "seed": 110, "stream": False}
        used = 0
        if budget:
            # Keep intermediate generation inside this request. Never persist or report its text.
            first = self.call(
                "completion",
                deadline - monotonic(),
                {
                    **opts,
                    "prompt": prompt,
                    "n_predict": budget,
                    "stop": ["</think>"],
                    "cache_prompt": False,
                },
            )
            if first.get("truncated"):
                raise ValueError("prompt truncated")
            used = first["tokens_predicted"]
            prompt += first.pop("content").replace("<|", r"\u003c|")
        if self.newer:
            prompt += "\n</think>\n\n"
        result = self.call(
            "completion",
            deadline - monotonic(),
            {
                **opts,
                "prompt": prompt,
                "n_predict": OUTPUT,
                "json_schema": schema,
                "cache_prompt": bool(budget),
            },
        )
        if result.get("truncated") or result.get("stop_type") == "limit":
            raise ValueError("incomplete response")
        if monotonic() > deadline:
            raise TimeoutError("inference timed out")
        return decode_json(result["content"]), dict(
            input=n, intermediate=used, output=result["tokens_predicted"]
        )


@contextmanager
def local_server(server: Path, model: Path, work: Path, *, newer: bool) -> Iterator[Local]:
    checksum(server, SERVER)
    checksum(model, QWEN35 if newer else MODEL)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with TemporaryDirectory(dir=work) as tmp:
        key = secrets.token_hex(32)
        file = Path(tmp) / "key"
        file.write_text(key + "\n")
        file.chmod(0o600)
        local = Local(port, key, newer)
        with subprocess.Popen(
            [
                str(server.resolve()),
                "-m",
                str(model.resolve()),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--threads",
                "4",
                "--parallel",
                "1",
                "--ctx-size",
                str(CONTEXT),
                "--gpu-layers",
                "auto",
                "--no-jinja",
                "--no-webui",
                "--no-context-shift",
                "--no-warmup",
                "--api-key-file",
                str(file.resolve()),
                "--log-disable",
            ],
            env={"PATH": os.defpath, "HOME": tmp, "TMPDIR": tmp, "LC_ALL": "C"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as process:
            try:
                deadline = monotonic() + 90
                while process.poll() is None and monotonic() < deadline:
                    try:
                        ready = local.call("health", 2).get("status") == "ok"
                    except OSError:
                        ready = False
                    if ready:
                        yield local
                        return
                    sleep(0.2)
                raise RuntimeError("local model did not start")
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
