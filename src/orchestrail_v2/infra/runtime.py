"""Run immutable data-only previews on a local Docker Engine."""

import base64
import json
import os
import re
import time
from contextlib import contextmanager, suppress

import httpx

from ..diagnostics import PrivateDict, run_child
from ..workspace.platform import docker_endpoint

SERVER = """
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json,base64,time,os,signal
signal.alarm(86460)
while not os.path.exists('/data/ready'): time.sleep(.05)
with open('/data/ready') as f: data=json.load(f)
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in data: return self.send_error(404)
        self.send_response(200)
        self.send_header('Content-Type','text/html' if self.path=='/' else 'application/json')
        self.end_headers()
        self.wfile.write(base64.b64decode(data[self.path]))
    def log_message(self,*args): pass
ThreadingHTTPServer(('0.0.0.0',8080),Handler).serve_forever()
"""
LOAD = """import sys,os
open('/data/in','wb').write(sys.stdin.buffer.read())
os.rename('/data/in','/data/ready')
"""


def docker(*args, data=None):
    result = run_child(
        ["docker", "--host", docker_endpoint(), *args],
        input=data,
        capture_output=True,
        timeout=6,
        env=PrivateDict(PATH=os.environ["PATH"], HOME=os.devnull),
    )
    if result.returncode:
        raise RuntimeError("Docker operation failed")
    return result.stdout.decode().strip()


class DockerRuntimeAdapter:
    def __init__(self, run, lease, image):
        if not all(
            re.fullmatch("[a-f0-9]{32}", v) for v in (run, lease)
        ) or not re.fullmatch("sha256:[a-f0-9]{64}", image):
            raise ValueError("invalid runtime binding")
        self.run = run
        self.net = "net-run-" + run
        self.name = "preview-" + lease
        self.image = image

    def port(self):
        address = docker("port", self.name, "8080/tcp")
        if not re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", address):
            raise ValueError("invalid port")
        return "http://" + address

    def stop(self):
        with suppress(Exception):
            docker("rm", "-f", self.name)
        with suppress(Exception):
            docker("network", "rm", self.net)

    @contextmanager
    def serve(self, files, *, keep=False, existing=False):
        if existing:
            yield self.port()
            return
        success = False
        docker(
            "network",
            "create",
            "--driver",
            "bridge",
            "--label",
            "orchestrail.preview",
            self.net,
        )
        try:
            docker(
                "run",
                "--pull=never",
                "--detach",
                "--rm",
                "--name",
                self.name,
                "--label",
                "orchestrail.node=" + os.getenv("ORCHESTRAIL_NODE", "runner-sh-02"),
                "--label",
                "orchestrail.run=" + self.run,
                "--network",
                self.net,
                "--read-only",
                "--user",
                "65534:65534",
                "--security-opt",
                "no-new-privileges",
                "--cap-drop",
                "ALL",
                "--pids-limit",
                "32",
                "--memory",
                "96m",
                "--log-driver",
                "none",
                "--tmpfs",
                "/data:rw,noexec,nosuid,size=8m,uid=65534,gid=65534,mode=0700",
                "-p",
                "127.0.0.1::8080",
                "--entrypoint",
                "python",
                self.image,
                "-I",
                "-B",
                "-c",
                SERVER,
            )
            docker(
                "exec",
                "--user",
                "65534:65534",
                "-i",
                self.name,
                "python",
                "-I",
                "-c",
                LOAD,
                data=json.dumps(
                    {
                        path: base64.b64encode(raw).decode()
                        for path, raw in files.items()
                    }
                ).encode(),
            )
            url = self.port()
            for _ in range(25):
                try:
                    if (
                        httpx.get(url + "/", timeout=0.3, trust_env=False).content
                        == files["/"]
                    ):
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("preview unavailable")
            yield url
            success = True
        finally:
            if not success or not (keep() if callable(keep) else keep):
                self.stop()
