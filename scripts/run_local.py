"""Run the local server from the windowless Windows launcher."""

import sys
import traceback
from pathlib import Path


def main():
    log_dir = Path(__file__).resolve().parents[1] / '.local'
    log_dir.mkdir(exist_ok=True)
    with (log_dir / 'launcher.log').open('a', encoding='utf-8', buffering=1) as log:
        sys.stdout = sys.stderr = log
        try:
            import uvicorn

            uvicorn.run('backend.main:app', host='127.0.0.1', port=int(sys.argv[1]),
                        access_log=False, use_colors=False)
        except Exception:
            traceback.print_exc(file=log)
            return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
