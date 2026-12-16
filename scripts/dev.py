"""Run Vite Fast Refresh and the loopback API reloader as one workspace service."""

import argparse
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def backend_sources():
    stamps = {}
    for file in (ROOT / 'backend').rglob('*'):
        if file.suffix in {'.py', '.sql'}:
            try:
                stamps[file] = file.stat().st_mtime_ns
            except FileNotFoundError:
                continue
    return stamps


def stop_backend(worker):
    if worker is None or worker.poll() is not None:
        return
    try:
        worker.stdin.write(b'stop\n')
        worker.stdin.flush()
    except OSError:
        pass
    try:
        worker.wait(timeout=6)
    except subprocess.TimeoutExpired:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(worker.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if worker.poll() is None:
            worker.kill()
        worker.wait(timeout=5)
    finally:
        worker.stdin.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--backend-port', type=int, default=8767)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    if args.port == args.backend_port or not all(1 <= port <= 65535 for port in (args.port, args.backend_port)):
        parser.error('Specify two different TCP ports between 1 and 65535')
    for port in (args.port, args.backend_port):
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1', port)) == 0:
                parser.error(f'Port {port} is in use. Stop the existing workbench service before switching modes.')

    node = shutil.which('node')
    vite = ROOT / 'frontend/node_modules/vite/bin/vite.js'
    if not node or not vite.is_file() or not (ROOT / 'frontend/node_modules/@vitejs/plugin-react').is_dir():
        parser.error('Install the frontend dependencies with scripts/setup.ps1 before starting debug mode.')

    env = dict(os.environ, NOVEL_DEV_MODE='1', NOVEL_DEV_BACKEND_PORT=str(args.backend_port),
               NOVEL_DEV_FRONTEND_PORT=str(args.port),
               NOVEL_DEV_SESSION_TOKEN=secrets.token_urlsafe(32), PYTHONIOENCODING='utf-8')
    data_root = Path(env.get('NOVEL_DATA_DIR', ROOT / 'data')).resolve()
    env['NOVEL_DATA_DIR'] = str(data_root)
    log_dir = data_root / '.debug'
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / 'events.jsonl').touch(exist_ok=True)
    console_path = log_dir / 'dev-console.log'
    print(f'Debug console: {console_path}', flush=True)
    worker = vite_process = None
    with console_path.open('w', encoding='utf-8') as log:
        def start_backend():
            return subprocess.Popen(
                [sys.executable, '-m', 'scripts.dev_worker', str(args.backend_port)],
                cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
            )

        try:
            sources = backend_sources()
            worker = start_backend()
            vite_process = subprocess.Popen(
                [node, str(vite), '--host', '127.0.0.1', '--port', str(args.port), '--strictPort'],
                cwd=ROOT / 'frontend', env=env, stdout=log, stderr=subprocess.STDOUT,
            )
            url = f'http://127.0.0.1:{args.port}'
            cutoff = time.monotonic() + 25
            while time.monotonic() < cutoff and vite_process.poll() is None:
                try:
                    with urllib.request.urlopen(url + '/api/debug/settings', timeout=1) as response:
                        if response.status == 200:
                            break
                except (OSError, urllib.error.URLError):
                    time.sleep(.25)
            else:
                print('Could not start the debug service. See the debug console.', file=sys.stderr)
                return 1
            print(f'Debug workbench: {url} (Ctrl+C to stop)', flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            while vite_process.poll() is None:
                time.sleep(.5)
                changed = backend_sources()
                if changed != sources:
                    sources = changed
                    print('Backend source changed. Reloading API.', flush=True)
                    stop_backend(worker)
                    worker = start_backend()
            return 1
        except KeyboardInterrupt:
            return 0
        finally:
            if vite_process is not None and vite_process.poll() is None:
                vite_process.terminate()
                try:
                    vite_process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    vite_process.kill()
            stop_backend(worker)


if __name__ == '__main__':
    raise SystemExit(main())
