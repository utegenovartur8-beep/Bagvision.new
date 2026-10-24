"""Browser-only isolated ASGI service with a public CC0 photograph, never production."""
import asyncio
import base64
from pathlib import Path
import pitch_browser_bridge as bridge

original=bridge.fixtures

def public_fixtures(manifest=None):
    files=original(None)
    image=(Path(__file__).resolve().parents[1]/'frontend/public-assets/backpack.jpg').read_bytes()
    files.update(reference=base64.b64encode(image).decode(),query=base64.b64encode(image).decode())
    return files

bridge.fixtures=public_fixtures
if __name__=='__main__':asyncio.run(bridge.serve(None))
