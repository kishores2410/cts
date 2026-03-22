"""Routes for local database operations — test case CRUD, orchestrated runs, dashboard."""

import logging
import time
import uuid
import threading

log = logging.getLogger("teststudio.local")
from datetime import datetime, timezone
from fastapi import APIRouter, Query
from pydantic import BaseModel
from app.services import db_service, testcase_service

router = APIRouter(prefix="/local", tags=["Local DB"])


# ---- Models ----

class SaveTestCasesRequest(BaseModel):
    cases: list[dict]


class UpdateTestCaseRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    priority: str | None = None
    test_type: str | None = None
    observations: list | None = None
    status: str | None = None


# ---- Test Cases CRUD ----

@router.post("/test-cases")
def save_test_cases(req: SaveTestCasesRequest):
    """Bulk save test cases to local database."""
    log.info(f"Saving {len(req.cases)} test cases to DB")
    results = db_service.save_test_cases(req.cases)
    log.info(f"Saved {len(results)} test cases")
    return {"saved": len(results), "results": results}


@router.get("/test-cases")
def list_test_cases(
    flow_id: str = Query(default=None),
    source: str = Query(default=None),
    status: str = Query(default=None),
    instance_id: str = Query(default=None),
):
    """List test cases from local database with optional filters."""
    return db_service.get_test_cases(flow_id=flow_id, source=source, status=status, instance_id=instance_id)


@router.get("/test-cases/{tc_id}")
def get_test_case(tc_id: str):
    tc = db_service.get_test_case(tc_id)
    if not tc:
        return {"error": "Not found"}
    return tc


@router.put("/test-cases/{tc_id}")
def update_test_case(tc_id: str, req: UpdateTestCaseRequest):
    result = db_service.update_test_case(tc_id, req.model_dump(exclude_none=True))
    if not result:
        return {"error": "Not found"}
    return result


@router.delete("/test-cases/{tc_id}")
def delete_test_case(tc_id: str):
    db_service.delete_test_case_local(tc_id)
    return {"deleted": True}


# ---- Comments ----

class CommentRequest(BaseModel):
    text: str
    author: str | None = "User"

@router.post("/test-cases/{tc_id}/comment")
def add_comment(tc_id: str, req: CommentRequest):
    result = db_service.add_comment(tc_id, req.text, req.author or "User")
    if not result:
        return {"error": "Test case not found"}
    return result


# ---- Orchestrated Run (Async) ----

def _run_in_background(tc_id: str, run_id: str, tc: dict, observations: list):
    """Background worker that creates, executes, polls, and cleans up."""
    import json as _json
    log.info(f"[RUN {run_id[:8]}] Starting background execution for '{tc['name']}'")
    started_at = datetime.now(timezone.utc).isoformat()
    start_time = time.time()

    # Create in Connect
    log.info(f"[RUN {run_id[:8]}] Creating test case in Connect...")
    create_result = testcase_service.create_test_case(
        instance_id=tc["instance_id"],
        name=tc["name"],
        flow_id=tc["flow_id"],
        channel=tc["channel"],
        observations=observations,
        description=tc.get("description", ""),
        source_phone=tc.get("source_phone", ""),
        status="PUBLISHED",
    )

    if create_result.get("status") == "ERROR":
        log.error(f"[RUN {run_id[:8]}] Create failed: {create_result.get('error', '')[:100]}")
        db_service.update_test_run(run_id, {
            "status": "error",
            "error_message": create_result.get("error", "Failed to create in Connect"),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        })
        return

    connect_tc_id = create_result["test_case_id"]
    log.info(f"[RUN {run_id[:8]}] Created in Connect: {connect_tc_id[:12]}... Executing...")

    # Execute
    exec_result = testcase_service.start_execution(tc["instance_id"], connect_tc_id)
    if exec_result.get("status") == "ERROR":
        log.error(f"[RUN {run_id[:8]}] Execute failed: {exec_result.get('error', '')[:100]}")
        _cleanup_connect(tc["instance_id"], connect_tc_id)
        db_service.update_test_run(run_id, {
            "status": "error",
            "error_message": exec_result.get("error", "Failed to execute"),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        })
        return

    execution_id = exec_result["execution_id"]
    log.info(f"[RUN {run_id[:8]}] Execution started: {execution_id[:12]}... Polling...")

    # Poll (max 40 × 3s = 2 min)
    final_status = "timeout"
    summary = {}
    for _ in range(40):
        time.sleep(3)
        summary = testcase_service.get_execution_summary(tc["instance_id"], connect_tc_id, execution_id)
        s = summary.get("status", "")
        if s in ("PASSED", "FAILED", "STOPPED"):
            final_status = s.lower()
            break

    duration = int((time.time() - start_time) * 1000)
    log.info(f"[RUN {run_id[:8]}] Poll complete: {final_status} | Pass:{summary.get('observations_passed',0)} Fail:{summary.get('observations_failed',0)} ({duration}ms)")

    # Capture records
    records = testcase_service.get_execution_records(tc["instance_id"], connect_tc_id, execution_id)
    log.info(f"[RUN {run_id[:8]}] Got {len(records)} execution records. Cleaning up Connect...")

    # Cleanup Connect
    _cleanup_connect(tc["instance_id"], connect_tc_id)
    log.info(f"[RUN {run_id[:8]}] Connect cleanup done. Saving to DB...")

    # Save results
    db_service.update_test_run(run_id, {
        "status": final_status,
        "observations_passed": summary.get("observations_passed", 0),
        "observations_failed": summary.get("observations_failed", 0),
        "total_observations": summary.get("total_observations", 0),
        "records": records,
        "duration_ms": duration,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    })
    log.info(f"[RUN {run_id[:8]}] DONE: {final_status}")


@router.post("/test-cases/{tc_id}/run")
def run_test_case(tc_id: str):
    """Start test execution asynchronously. Returns immediately with run_id.
    Frontend polls GET /api/local/test-runs/{run_id} for status updates.
    """
    tc = db_service.get_test_case(tc_id)
    if not tc:
        return {"error": "Test case not found"}

    observations = tc["observations"]
    if isinstance(observations, str):
        import json
        observations = json.loads(observations)

    # Create run record immediately
    run_id = str(uuid.uuid4())
    db_service.save_test_run({
        "id": run_id,
        "test_case_id": tc_id,
        "test_case_name": tc["name"],
        "instance_id": tc["instance_id"],
        "flow_name": tc.get("flow_name", ""),
        "source": tc.get("source", ""),
        "status": "running",
        "started_at": datetime.now(timezone.utc).isoformat(),
    })

    # Run in background thread
    thread = threading.Thread(target=_run_in_background, args=(tc_id, run_id, tc, observations), daemon=True)
    thread.start()

    return {"run_id": run_id, "status": "running"}


def _cleanup_connect(instance_id: str, test_case_id: str):
    """Delete temporary test case from Connect."""
    try:
        testcase_service.delete_test_case(instance_id, test_case_id)
    except Exception:
        pass  # Best effort cleanup


# ---- Test Runs ----

@router.get("/test-runs")
def list_test_runs(
    test_case_id: str = Query(default=None),
    status: str = Query(default=None),
    limit: int = Query(default=50),
):
    return db_service.get_test_runs(test_case_id=test_case_id, status=status, limit=limit)


@router.get("/test-runs/{run_id}")
def get_test_run(run_id: str):
    run = db_service.get_test_run(run_id)
    if not run:
        return {"error": "Not found"}
    return run


# ---- Dashboard ----

@router.get("/dashboard/stats")
def dashboard_stats():
    return db_service.get_dashboard_stats()
