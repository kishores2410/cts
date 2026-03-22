"""Routes for AWS Connect resources — instances, flows, flow analysis."""

from fastapi import APIRouter, Query
from app.services import connect_service
from app.config import DEFAULT_INSTANCE_ID

router = APIRouter(prefix="/connect", tags=["Connect"])


@router.get("/instances")
def get_instances(region: str = Query(default=None)):
    """List all Connect instances in the AWS account."""
    return connect_service.list_instances(region)


@router.get("/flows")
def get_flows(
    instance_id: str = Query(default=DEFAULT_INSTANCE_ID),
    region: str = Query(default=None),
):
    """List all contact flows for a Connect instance."""
    flows = connect_service.list_flows(instance_id, region)
    return flows


@router.get("/flows/{flow_id}")
def get_flow_detail(
    flow_id: str,
    instance_id: str = Query(default=DEFAULT_INSTANCE_ID),
    region: str = Query(default=None),
):
    """Get full flow details with parsed content."""
    return connect_service.describe_flow(instance_id, flow_id, region)


@router.get("/phone-numbers")
def get_phone_numbers(
    instance_id: str = Query(default=DEFAULT_INSTANCE_ID),
    region: str = Query(default=None),
):
    """List phone numbers claimed by a Connect instance."""
    return connect_service.list_phone_numbers(instance_id, region)


@router.get("/flows/{flow_id}/analyze")
def analyze_flow(
    flow_id: str,
    instance_id: str = Query(default=DEFAULT_INSTANCE_ID),
    region: str = Query(default=None),
):
    """Analyze a flow — extract blocks, paths, decision points, lambdas, etc."""
    flow = connect_service.describe_flow(instance_id, flow_id, region)
    analysis = connect_service.parse_flow_graph(flow["content"])
    return {
        "flow_id": flow_id,
        "flow_name": flow["name"],
        **analysis,
    }
