"""Real-weight holdout check on current engine; isolated files, no HTTP/browser/cloud.

The retired demo-login HTTP smoke no longer represented the cookie application.
Use tests/run_pitch_browser.sh for the current UI/ASGI workflow on Ubuntu.
"""
from tools.audit_search import main

if __name__ == '__main__':
    main()
