"""Routes for test case management — create, list, execute, results."""

from fastapi import APIRouter, Query
from pydantic import BaseModel
from app.services import connect_service, bedrock_service, testcase_service
from app.services.flow_context import gather_flow_context
from app.services.test_generator import generate_full_test_suite
from app.models.schemas import TestCaseCreate, AIAutoGenRequest, AIAssistedRequest
from app.config import DEFAULT_INSTANCE_ID

router = APIRouter(prefix="/tests", tags=["Tests"])


# ---- MODE 1a: AI Auto-Generate Definitions (fast, 5-10s) ----

@router.post("/ai/auto-generate/definitions")
def ai_auto_generate_definitions(req: AIAutoGenRequest):
    """Full pipeline: understand flow → discover paths → generate all test cases.
    Returns definitions with observations already included."""
    result = generate_full_test_suite(req.instance_id, req.flow_id, req.channel)
    # Return in the format the frontend expects
    return {
        "flow_name": result["flow_name"],
        "flow_id": req.flow_id,
        "analysis": {
            "total_blocks": result.get("total_paths", 0),
            "paths": result["total_paths"],
            "decision_points": result["total_paths"],
            "lambdas": 0,
            "queues": 0,
        },
        "definitions": result["test_cases"],  # Each has observations already
    }


# ---- MODE 1b: Generate observations for a single definition ----

class ObservationRequest(BaseModel):
    instance_id: str
    flow_id: str
    channel: str = "VOICE_CALL"
    definition: dict

@router.post("/ai/auto-generate/observations")
def ai_generate_observations(req: ObservationRequest):
    """Step 2: Generate observations using full flow context."""
    ctx = gather_flow_context(req.instance_id, req.flow_id)
    observations = bedrock_service.generate_observations_v2(ctx, req.definition, req.channel)
    return {"observations": observations}


# ---- MODE 1 (legacy): AI Auto-Generate Full ----

@router.post("/ai/auto-generate")
def ai_auto_generate(req: AIAutoGenRequest):
    """AI auto-generates test cases for FULL flow coverage.

    Parses the flow graph, enumerates all paths, and uses Bedrock Claude
    to generate comprehensive test cases covering every branch.
    """
    # 1. Get and analyze the flow
    flow = connect_service.describe_flow(req.instance_id, req.flow_id)
    analysis = connect_service.parse_flow_graph(flow["content"])

    # 2. Send to Bedrock for AI test generation
    test_cases = bedrock_service.generate_full_coverage_tests(
        flow_name=flow["name"],
        flow_analysis=analysis,
        channel=req.channel,
    )

    return {
        "flow_name": flow["name"],
        "flow_id": req.flow_id,
        "total_paths": len(analysis["paths"]),
        "total_test_cases": len(test_cases),
        "test_cases": test_cases,
    }


# ---- MODE 2: AI-Assisted (Describe Scenario) ----

@router.post("/ai/assisted")
def ai_assisted(req: AIAssistedRequest):
    """AI generates test cases for a user-described scenario.

    User describes what they want to test in plain English,
    AI generates targeted test cases with edge cases.
    """
    # 1. Get and analyze the flow
    flow = connect_service.describe_flow(req.instance_id, req.flow_id)
    analysis = connect_service.parse_flow_graph(flow["content"])

    # 2. Send to Bedrock with scenario description
    test_cases = bedrock_service.generate_scenario_tests(
        flow_name=flow["name"],
        flow_analysis=analysis,
        scenario=req.scenario_description,
        channel=req.channel,
    )

    return {
        "flow_name": flow["name"],
        "flow_id": req.flow_id,
        "scenario": req.scenario_description,
        "total_test_cases": len(test_cases),
        "test_cases": test_cases,
    }


# ---- MODE 3: Manual Test Case Creation ----

@router.post("/manual/create")
def create_manual_test(req: TestCaseCreate):
    """Manually create a test case with user-defined interaction steps.

    Steps are converted to Connect interaction groups and submitted
    to the Connect simulation API.
    """
    # Convert steps to Connect Testing Language observations
    observations = _steps_to_observations(req.steps)

    result = testcase_service.create_test_case(
        instance_id=req.instance_id,
        name=req.name,
        flow_id=req.flow_id,
        channel=req.channel,
        observations=observations,
        description=req.description,
        source_phone=req.source_phone,
        destination_phone=req.destination_phone,
        status=req.status,
    )
    return result


# ---- Create from AI-generated test cases ----

@router.post("/create-from-ai")
def create_from_ai(
    instance_id: str,
    flow_id: str,
    test_cases: list[dict],
    channel: str = "CHAT",
):
    """Create Connect test cases from AI-generated test case definitions.

    Takes the output from /ai/auto-generate or /ai/assisted and creates
    actual test cases in Connect's simulation engine.
    """
    results = []
    for tc in test_cases:
        result = testcase_service.create_test_case(
            instance_id=instance_id,
            name=tc.get("name", "AI Generated Test"),
            flow_id=flow_id,
            channel=tc.get("channel", channel),
            observations=tc.get("observations", []),
            description=tc.get("description", ""),
            status="PUBLISHED",
        )
        results.append(result)
    return {"created": len(results), "results": results}


# ---- Execution ----

@router.post("/execute/{test_case_id}")
def execute_test(
    test_case_id: str,
    instance_id: str = Query(default=DEFAULT_INSTANCE_ID),
):
    """Execute a test case using Connect's simulation engine."""
    return testcase_service.start_execution(instance_id, test_case_id)


@router.get("/executions")
def list_executions(
    instance_id: str = Query(default=DEFAULT_INSTANCE_ID),
    test_case_id: str = Query(default=None),
):
    """List test case executions."""
    return testcase_service.list_executions(instance_id, test_case_id)


@router.get("/executions/{execution_id}/summary")
def get_execution_summary(
    execution_id: str,
    test_case_id: str,
    instance_id: str = Query(default=DEFAULT_INSTANCE_ID),
):
    """Get execution summary — pass/fail counts."""
    return testcase_service.get_execution_summary(instance_id, test_case_id, execution_id)


@router.get("/executions/{execution_id}/records")
def get_execution_records(
    execution_id: str,
    test_case_id: str,
    instance_id: str = Query(default=DEFAULT_INSTANCE_ID),
):
    """Get step-by-step execution records for debugging."""
    return testcase_service.get_execution_records(instance_id, test_case_id, execution_id)


@router.get("/list")
def list_test_cases(instance_id: str = Query(default=DEFAULT_INSTANCE_ID)):
    """List all test cases for an instance."""
    return testcase_service.list_test_cases(instance_id)


# ---- Helpers ----

def _steps_to_observations(steps) -> list[dict]:
    """Convert user-defined steps to Connect Testing Language Observations."""
    from app.services.testcase_service import build_observations_from_steps

    converted_steps = []

    # Always start with TestInitiated
    converted_steps.append({"id": "init", "type": "test_initiated", "actions": []})

    for i, step in enumerate(steps):
        s = {"id": f"step_{i}", "actions": []}

        if step.type == "observe":
            s["type"] = "message_received"
            s["text"] = step.value
            s["matching"] = "Similarity"

        elif step.type == "action":
            s["type"] = "message_received"
            s["text"] = ""
            value = step.value
            if value.upper().startswith("DTMF"):
                parts = value.split()
                for p in parts:
                    if p.isdigit() or p in ("*", "#"):
                        value = p
                        break
                s["actions"].append({"id": f"send_{i}", "type": "send_dtmf", "value": int(value) if value.isdigit() else value})
            else:
                s["actions"].append({"id": f"send_{i}", "type": "send_text", "value": value})

        elif step.type == "check":
            s["type"] = "message_received"
            s["text"] = ""
            parts = step.value.split("==")
            key = parts[0].strip()
            val = parts[1].strip() if len(parts) > 1 else "true"
            s["actions"].append({"id": f"assert_{i}", "type": "assert", "namespace": f"$.{key}", "operator": "Equals", "operand": val})

        if s.get("type"):
            converted_steps.append(s)

    # End with TestControl
    converted_steps.append({
        "id": "end",
        "type": "message_received",
        "text": "",
        "actions": [{"id": "end_test", "type": "end_test"}],
    })

    return build_observations_from_steps(converted_steps)
