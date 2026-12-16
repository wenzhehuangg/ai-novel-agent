"""Run from any directory; --check fails when the stored contract is stale."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.main import app  # noqa: E402

target = ROOT / 'frontend/openapi.json'
schema = app.openapi()
if '--check' in sys.argv:
    if not target.exists() or json.loads(target.read_text(encoding='utf-8')) != schema:
        raise SystemExit('OpenAPI contract changed. Run npm run generate:api in frontend.')
    print('OpenAPI contract is current.')
else:
    target.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding='utf-8')
    print(target)
