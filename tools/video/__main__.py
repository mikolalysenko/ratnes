"""Run with `python3 tools/video ...` or `python3 -m tools.video ...`."""
import os
import sys

if not __package__:
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from tools.video.cli import main
else:
    from .cli import main

sys.exit(main())
