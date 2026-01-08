from __future__ import annotations

import uuid


def new_job_id() -> str:
    return f"job_{uuid.uuid4()}"


def new_run_id() -> str:
    return f"run_{uuid.uuid4()}"


def new_attempt_id() -> str:
    return f"att_{uuid.uuid4()}"
