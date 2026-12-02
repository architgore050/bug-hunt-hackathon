#!/usr/bin/env python3
"""Evaluator worker entry point (REM-002).

WAVE 1 STATUS — HONEST: this module is still a thin alias for ``worker.main``
(the durable job loop). A real distinct evaluator process with its own
``evaluator_app`` app-schema identity and read-only ``gt_reader`` GT identity
lands in Wave 3; until then deployments start ``worker.py`` directly, which
holds BOTH the app and GT credentials (transitional, tracked in
docs/implementation/REM-002/). The participant API process itself holds no GT
credential as of Wave 1 (app.participant_app).

Run with:  python evaluator_worker.py   (see scripts/run_dev.sh)
"""

from __future__ import annotations

import sys

from worker import main

if __name__ == "__main__":
    sys.exit(main())
