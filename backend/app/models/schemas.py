"""Pydantic models for API request/response schemas."""

from pydantic import BaseModel
from typing import Optional


# ---- Connect Resources ----

class ConnectInstance(BaseModel):
    id: str
    name: str
    status: str


class ContactFlow(BaseModel):
    id: str
    name: str
    flow_type: str
    state: str


class FlowAnalysis(BaseModel):
    flow_id: str
    flow_name: str
    total_blocks: int
    block_types: dict
    decision_points: list
    paths: list
    lambdas: list
    lex_bots: list
    queues: list
    prompts: list


# ---- Test Case ----

class InteractionStep(BaseModel):
    type: str          # observe, action, check, mock
    value: str         # the content/assertion
    event_type: Optional[str] = None   # for observe: message_received, action_triggered, test_started
    matching: Optional[str] = None     # Contains or Similar
    actor: Optional[str] = None        # System, Customer, Agent


class TestCaseCreate(BaseModel):
    name: str
    description: Optional[str] = ""
    instance_id: str
    flow_id: str
    channel: str = "VOICE_CALL"   # VOICE_CALL or CHAT
    source_phone: Optional[str] = None
    destination_phone: Optional[str] = None
    steps: list[InteractionStep]
    status: str = "PUBLISHED"     # PUBLISHED or SAVED


class TestCaseResponse(BaseModel):
    test_case_id: str
    test_case_arn: Optional[str] = None
    name: str
    status: str


# ---- AI Generation ----

class AIAutoGenRequest(BaseModel):
    instance_id: str
    flow_id: str
    channel: str = "CHAT"


class AIAssistedRequest(BaseModel):
    instance_id: str
    flow_id: str
    channel: str = "CHAT"
    scenario_description: str


# ---- Execution ----

class ExecutionResponse(BaseModel):
    test_case_id: str
    execution_id: str
    status: str


class ExecutionSummary(BaseModel):
    execution_id: str
    status: str
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    observations_passed: int = 0
    observations_failed: int = 0
    total_observations: int = 0


class ExecutionRecord(BaseModel):
    observation_id: str
    status: str
    record: str
    timestamp: float
