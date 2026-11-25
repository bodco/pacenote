"""LiveTips M0 spike: event-driven Claude API tips on top of live-transcriber files.

Nothing here touches the running live-transcriber. The spike reads a transcript (live or
recorded) and writes its own <stem>.app.* files.
"""
import os as _os

__version__ = "0.1.0"

# PB-64: a Regenerate request (LT_OWN_PGROUP=1 from the app) leads its own process group, so a call start can end it
# together with the AI command it runs (Claude Code, Codex) and wait until all of them have exited.
if _os.environ.get("LT_OWN_PGROUP") == "1":
    try:
        _os.setpgrp()
    except OSError:
        pass
    _os.environ.pop("LT_OWN_PGROUP", None)   # a nested livetips_m0 child stays in this group, so it is ended with it
