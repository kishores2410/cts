"""AWS Connect service — list instances, flows, describe & parse flow JSON."""

import json
import boto3
from app.config import AWS_REGION


def get_client(region: str = None):
    return boto3.client("connect", region_name=region or AWS_REGION)


def list_phone_numbers(instance_id: str, region: str = None) -> list[dict]:
    """List phone numbers claimed by a Connect instance."""
    client = get_client(region)
    try:
        resp = client.list_phone_numbers_v2(
            TargetArn=f"arn:aws:connect:{region or AWS_REGION}:039289871235:instance/{instance_id}"
        )
        return [
            {"phone": p["PhoneNumber"], "type": p.get("PhoneNumberType", "")}
            for p in resp.get("ListPhoneNumbersSummaryList", [])
        ]
    except Exception:
        return []


def list_instances(region: str = None) -> list[dict]:
    """List all Connect instances in the account."""
    client = get_client(region)
    resp = client.list_instances()
    return [
        {
            "id": inst["Id"],
            "name": inst.get("InstanceAlias", ""),
            "status": inst.get("InstanceStatus", ""),
        }
        for inst in resp.get("InstanceSummaryList", [])
    ]


def list_flows(instance_id: str, region: str = None) -> list[dict]:
    """List all contact flows for an instance."""
    client = get_client(region)
    flows = []
    paginator_token = None

    while True:
        kwargs = {"InstanceId": instance_id, "MaxResults": 100}
        if paginator_token:
            kwargs["NextToken"] = paginator_token

        resp = client.list_contact_flows(**kwargs)
        for f in resp.get("ContactFlowSummaryList", []):
            flows.append({
                "id": f["Id"],
                "name": f["Name"],
                "flow_type": f.get("ContactFlowType", ""),
                "state": f.get("ContactFlowState", ""),
            })

        paginator_token = resp.get("NextToken")
        if not paginator_token:
            break

    return flows


def describe_flow(instance_id: str, flow_id: str, region: str = None) -> dict:
    """Get full flow details including parsed content JSON."""
    client = get_client(region)
    resp = client.describe_contact_flow(
        InstanceId=instance_id,
        ContactFlowId=flow_id,
    )
    flow = resp["ContactFlow"]
    content = json.loads(flow.get("Content", "{}"))
    return {
        "id": flow["Id"],
        "name": flow["Name"],
        "arn": flow["Arn"],
        "type": flow.get("Type", ""),
        "state": flow.get("State", ""),
        "content": content,
    }


def parse_flow_graph(content: dict) -> dict:
    """Parse a Connect flow JSON into a structured graph for LLM context.

    Extracts blocks, decision points, Lambda calls, Lex bots, queues,
    prompts, and enumerates all possible paths through the flow.
    """
    actions = content.get("Actions", [])
    metadata = content.get("Metadata", {}).get("ActionMetadata", {})
    start_action = content.get("StartAction", "")

    # Build action lookup
    action_map = {}
    for action in actions:
        action_map[action["Identifier"]] = action

    # Classify blocks
    block_types = {}
    lambdas = []
    lex_bots = []
    queues = []
    prompts = []
    decision_points = []
    hours_of_operation = []

    for action in actions:
        aid = action["Identifier"]
        atype = action.get("Type", "")
        params = action.get("Parameters", {})

        # Get friendly name from metadata
        meta = metadata.get(aid, {})
        friendly_name = aid
        if meta.get("isFriendlyName"):
            friendly_name = aid  # The ID itself is the friendly name
        elif "ActionMetadata" in metadata and isinstance(metadata.get(aid), dict):
            friendly_name = aid

        block_types[atype] = block_types.get(atype, 0) + 1

        if atype == "InvokeLambdaFunction":
            # ARN can be LambdaFunctionARN (uppercase) or LambdaFunctionArn (lowercase)
            arn = params.get("LambdaFunctionARN", params.get("LambdaFunctionArn", ""))
            lambda_meta = meta.get("parameters", {}).get("LambdaFunctionARN", {})
            display_name = lambda_meta.get("displayName", arn.split(":")[-1] if arn else aid)
            lambdas.append({
                "id": aid,
                "name": display_name,
                "arn": arn,
                "invocation_attributes": params.get("LambdaInvocationAttributes", {}),
            })

        elif atype == "ConnectParticipantWithLexBot":
            lex_arn = params.get("LexV2Bot", {}).get("AliasArn", "")
            lex_bots.append({
                "id": aid,
                "name": params.get("LexBot", {}).get("Name", params.get("LexV2Bot", {}).get("Name", aid)),
                "alias": params.get("LexBot", {}).get("Alias", ""),
                "arn": lex_arn,
            })

        elif atype == "CheckHoursOfOperation":
            hop_arn = params.get("HoursOfOperationId", "")
            hop_meta = meta.get("parameters", {}).get("HoursOfOperationId", {})
            hop_name = hop_meta.get("displayName", aid)
            hours_of_operation.append({
                "id": aid,
                "name": hop_name,
                "arn": hop_arn,
            })

        elif atype in ("TransferToQueue", "TransferContactToQueue"):
            queue_meta = meta.get("parameters", {}).get("QueueId", {})
            q_arn = params.get("QueueId", "")
            queues.append({
                "id": aid,
                "name": queue_meta.get("displayName", aid),
                "arn": q_arn,
            })

        elif atype == "UpdateContactTargetQueue":
            queue_meta = meta.get("parameters", {}).get("QueueId", {})
            q_name = queue_meta.get("displayName", "")
            q_arn = params.get("QueueId", "")
            if meta.get("queue"):
                q_name = meta["queue"].get("text", q_name)
            queues.append({
                "id": aid,
                "name": q_name or aid,
                "arn": q_arn,
            })

        elif atype in ("MessageParticipant", "PlayPrompt"):
            text = params.get("Text", params.get("PromptId", ""))
            prompts.append({
                "id": aid,
                "name": friendly_name,
                "text": text,
            })

        elif atype == "GetParticipantInput":
            conditions = action.get("Transitions", {}).get("Conditions", [])
            dtmf_options = [c.get("Condition", {}).get("Operands", [""])[0] for c in conditions]
            decision_points.append({
                "id": aid,
                "name": friendly_name,
                "type": "DTMF",
                "options": dtmf_options,
            })

        elif atype in ("Compare", "CheckAttribute", "CheckContactAttributes"):
            decision_points.append({
                "id": aid,
                "name": friendly_name,
                "type": "Condition",
            })

    # Enumerate paths using DFS
    paths = []
    _enumerate_paths(action_map, start_action, [], set(), paths, max_paths=50)

    return {
        "start_action": start_action,
        "total_blocks": len(actions),
        "block_types": block_types,
        "decision_points": decision_points,
        "lambdas": lambdas,
        "lex_bots": lex_bots,
        "queues": queues,
        "hours_of_operation": hours_of_operation,
        "prompts": prompts,
        "paths": paths,
        "actions_summary": _summarize_actions(actions, metadata),
    }


def _enumerate_paths(action_map, current_id, current_path, visited, all_paths, max_paths=50):
    """DFS path enumeration through the flow graph."""
    if len(all_paths) >= max_paths:
        return
    if current_id in visited:
        current_path.append(f"{current_id} (LOOP)")
        all_paths.append(list(current_path))
        current_path.pop()
        return
    if current_id not in action_map:
        all_paths.append(list(current_path))
        return

    action = action_map[current_id]
    atype = action.get("Type", "")
    label = f"{atype}:{current_id[:8]}"
    current_path.append(label)
    visited.add(current_id)

    transitions = action.get("Transitions", {})
    next_ids = set()

    # Default transition
    default_next = transitions.get("NextAction")
    if default_next:
        next_ids.add(default_next)

    # Conditional transitions
    for cond in transitions.get("Conditions", []):
        next_action = cond.get("NextAction")
        if next_action:
            next_ids.add(next_action)

    # Error transitions
    for err in transitions.get("Errors", []):
        next_action = err.get("NextAction")
        if next_action:
            next_ids.add(next_action)

    if not next_ids:
        all_paths.append(list(current_path))
    else:
        for nid in next_ids:
            _enumerate_paths(action_map, nid, current_path, visited.copy(), all_paths, max_paths)

    current_path.pop()


def _summarize_actions(actions, metadata):
    """Create a human-readable summary of each action for LLM context."""
    summary = []
    for action in actions:
        aid = action["Identifier"]
        atype = action.get("Type", "")
        params = action.get("Parameters", {})
        meta = metadata.get(aid, {})

        # Get friendly name
        name = aid
        if meta.get("isFriendlyName"):
            name = aid

        entry = {
            "id": aid,
            "type": atype,
            "name": name,
        }

        # Add relevant params
        if atype == "MessageParticipant":
            entry["text"] = params.get("Text", "")
        elif atype == "GetParticipantInput":
            entry["text"] = params.get("Text", "")
            conditions = action.get("Transitions", {}).get("Conditions", [])
            entry["dtmf_options"] = [
                c.get("Condition", {}).get("Operands", [""])[0]
                for c in conditions
            ]
        elif atype == "InvokeLambdaFunction":
            lambda_meta = meta.get("parameters", {}).get("LambdaFunctionARN", {})
            entry["lambda_name"] = lambda_meta.get("displayName", "")

        # Transitions
        transitions = action.get("Transitions", {})
        entry["next"] = transitions.get("NextAction", "")
        entry["conditions"] = len(transitions.get("Conditions", []))
        entry["errors"] = len(transitions.get("Errors", []))

        summary.append(entry)
    return summary
