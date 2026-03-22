"""Flow context gatherer — collects ALL information about a flow for AI test generation.

Reads: flow JSON, Lambda code, Hours of Operation schedule, Queue info, Lex bots.
Produces a single context object that gives the AI everything it needs.
"""

import json
import re
import logging
import boto3
import zipfile
import io
from app.config import AWS_REGION

log = logging.getLogger("teststudio.context")


def gather_flow_context(instance_id: str, flow_id: str, region: str = None) -> dict:
    """Gather complete context about a flow for AI test generation.

    Returns a dict with:
    - flow_name, flow_json (cleaned Actions + StartAction)
    - messages: all MessageParticipant texts in order
    - menus: all GetParticipantInput with exact text, DTMF options, routes
    - lambdas: name, ARN, source code
    - hours_of_operation: schedule, timezone
    - queues: name, ARN
    - lex_bots: intents, slots
    - phone_numbers: available numbers
    - flow_map: human-readable path description
    """
    connect = boto3.client("connect", region_name=region or AWS_REGION)
    rgn = region or AWS_REGION

    # 1. Get flow
    log.info(f"Gathering context for flow {flow_id}")
    resp = connect.describe_contact_flow(InstanceId=instance_id, ContactFlowId=flow_id)
    flow = resp["ContactFlow"]
    content = json.loads(flow["Content"])
    actions = content.get("Actions", [])
    start_action = content.get("StartAction", "")

    # Build action lookup
    action_map = {a["Identifier"]: a for a in actions}

    # 2. Extract all resources referenced in the flow
    messages = []
    menus = []
    lambda_arns = set()
    hop_arns = set()
    queue_arns = set()
    lex_bots_info = []

    for action in actions:
        atype = action.get("Type", "")
        params = action.get("Parameters", {})
        aid = action["Identifier"]
        transitions = action.get("Transitions", {})

        if atype == "MessageParticipant":
            messages.append({
                "id": aid,
                "text": params.get("Text", ""),
                "next": transitions.get("NextAction", ""),
            })

        elif atype == "GetParticipantInput":
            menu_text = params.get("Text", "")
            conditions = transitions.get("Conditions", [])
            errors = transitions.get("Errors", [])
            options = []
            for c in conditions:
                opt = c.get("Condition", {}).get("Operands", [""])[0]
                next_act = c.get("NextAction", "")
                # Look up what the next action says
                next_text = _get_action_text(action_map, next_act)
                options.append({"dtmf": opt, "next_action": next_act, "leads_to": next_text})
            error_routes = []
            for e in errors:
                next_act = e.get("NextAction", "")
                next_text = _get_action_text(action_map, next_act)
                error_routes.append({"error": e.get("ErrorType", ""), "next_action": next_act, "leads_to": next_text})
            menus.append({
                "id": aid,
                "prompt_text": menu_text,
                "store_input": params.get("StoreInput", "False"),
                "timeout_seconds": params.get("InputTimeLimitSeconds", "5"),
                "options": options,
                "errors": error_routes,
            })

        elif atype == "InvokeLambdaFunction":
            arn = params.get("LambdaFunctionARN", params.get("LambdaFunctionArn", ""))
            if arn:
                lambda_arns.add(arn)

        elif atype == "CheckHoursOfOperation":
            arn = params.get("HoursOfOperationId", "")
            if arn:
                hop_arns.add(arn)

        elif atype in ("UpdateContactTargetQueue", "TransferContactToQueue"):
            arn = params.get("QueueId", "")
            if arn:
                queue_arns.add(arn)

        elif atype == "ConnectParticipantWithLexBot":
            lex_arn = params.get("LexV2Bot", {}).get("AliasArn", "")
            if lex_arn:
                lex_bots_info.append({"arn": lex_arn})

    # 3. Look up Lambda source code
    lambdas = []
    if lambda_arns:
        lc = boto3.client("lambda", region_name=rgn)
        for arn in lambda_arns:
            func_name = arn.split(":")[-1]
            try:
                config = lc.get_function(FunctionName=func_name)
                runtime = config["Configuration"]["Runtime"]
                timeout = config["Configuration"]["Timeout"]
                # Get source code
                code_url = config["Code"]["Location"]
                import urllib.request
                resp_code = urllib.request.urlopen(code_url)
                z = zipfile.ZipFile(io.BytesIO(resp_code.read()))
                source = ""
                for name in z.namelist():
                    if name.endswith((".py", ".js", ".mjs", ".ts")):
                        source = z.read(name).decode("utf-8", errors="replace")[:3000]
                        break
                lambdas.append({
                    "name": func_name,
                    "arn": arn,
                    "runtime": runtime,
                    "timeout": timeout,
                    "source_code": source,
                })
                log.info(f"  Lambda {func_name}: {runtime}, {len(source)} chars source")
            except Exception as e:
                lambdas.append({"name": func_name, "arn": arn, "error": str(e)[:100]})
                log.warning(f"  Lambda {func_name}: {e}")

    # 4. Look up Hours of Operation
    hours = []
    for arn in hop_arns:
        try:
            hop_id = arn.split("/")[-1] if "/" in arn else arn
            hop_resp = connect.describe_hours_of_operation(InstanceId=instance_id, HoursOfOperationId=hop_id)
            hop = hop_resp["HoursOfOperation"]
            schedule = []
            for cfg in hop.get("Config", []):
                schedule.append({
                    "day": cfg["Day"],
                    "start": f"{cfg['StartTime']['Hours']}:{cfg['StartTime']['Minutes']:02d}",
                    "end": f"{cfg['EndTime']['Hours']}:{cfg['EndTime']['Minutes']:02d}",
                })
            hours.append({
                "name": hop["Name"],
                "arn": arn,
                "timezone": hop.get("TimeZone", ""),
                "schedule": schedule,
            })
            log.info(f"  Hours: {hop['Name']} ({hop.get('TimeZone', '')})")
        except Exception as e:
            hours.append({"arn": arn, "error": str(e)[:100]})

    # 5. Look up Queues
    queues = []
    for arn in queue_arns:
        try:
            q_id = arn.split("/")[-1] if "/" in arn else arn
            q_resp = connect.describe_queue(InstanceId=instance_id, QueueId=q_id)
            q = q_resp["Queue"]
            queues.append({"name": q["Name"], "arn": arn})
            log.info(f"  Queue: {q['Name']}")
        except Exception as e:
            queues.append({"arn": arn, "error": str(e)[:100]})

    # 6. Phone numbers
    phones = []
    try:
        ph_resp = connect.list_phone_numbers_v2(
            TargetArn=f"arn:aws:connect:{rgn}:039289871235:instance/{instance_id}"
        )
        phones = [{"phone": p["PhoneNumber"], "type": p.get("PhoneNumberType", "")}
                  for p in ph_resp.get("ListPhoneNumbersSummaryList", [])]
    except Exception:
        pass

    # 7. Build clean flow JSON (strip metadata, keep only Actions + StartAction)
    clean_flow = {
        "StartAction": start_action,
        "Actions": [{
            "Identifier": a["Identifier"],
            "Type": a["Type"],
            "Parameters": a.get("Parameters", {}),
            "Transitions": a.get("Transitions", {}),
        } for a in actions]
    }

    # 8. Build human-readable flow map
    flow_map = _build_flow_map(action_map, start_action)

    context = {
        "flow_name": flow["Name"],
        "flow_id": flow_id,
        "instance_id": instance_id,
        "flow_json": clean_flow,
        "messages": messages,
        "menus": menus,
        "lambdas": lambdas,
        "hours_of_operation": hours,
        "queues": queues,
        "phone_numbers": phones,
        "flow_map": flow_map,
        "total_actions": len(actions),
    }

    log.info(f"Context gathered: {len(actions)} actions, {len(messages)} messages, "
             f"{len(menus)} menus, {len(lambdas)} lambdas, {len(queues)} queues")
    return context


def _get_action_text(action_map: dict, action_id: str, depth: int = 0) -> str:
    """Follow the chain from an action to find the first message text."""
    if depth > 5 or action_id not in action_map:
        return ""
    action = action_map[action_id]
    text = action.get("Parameters", {}).get("Text", "")
    if text:
        return text[:100]
    # Follow the next action
    next_id = action.get("Transitions", {}).get("NextAction", "")
    if next_id:
        return _get_action_text(action_map, next_id, depth + 1)
    return ""


def _build_flow_map(action_map: dict, start_id: str) -> str:
    """Build a human-readable text description of the flow paths."""
    lines = []
    visited = set()

    def trace(aid, indent=0):
        if aid in visited or aid not in action_map or indent > 10:
            return
        visited.add(aid)
        action = action_map[aid]
        atype = action["Type"]
        params = action.get("Parameters", {})
        trans = action.get("Transitions", {})
        prefix = "  " * indent

        if atype == "MessageParticipant":
            text = params.get("Text", "")[:80]
            lines.append(f'{prefix}SAY: "{text}"')
            if trans.get("NextAction"):
                trace(trans["NextAction"], indent)

        elif atype == "GetParticipantInput":
            text = params.get("Text", "")[:80]
            lines.append(f'{prefix}ASK: "{text}"')
            for c in trans.get("Conditions", []):
                opt = c.get("Condition", {}).get("Operands", [""])[0]
                lines.append(f"{prefix}  IF press {opt}:")
                trace(c["NextAction"], indent + 2)
            for e in trans.get("Errors", []):
                lines.append(f"{prefix}  IF {e.get('ErrorType', 'error')}:")
                trace(e["NextAction"], indent + 2)

        elif atype == "CheckHoursOfOperation":
            lines.append(f"{prefix}CHECK HOURS:")
            for c in trans.get("Conditions", []):
                val = c.get("Condition", {}).get("Operands", [""])[0]
                label = "OPEN" if val == "True" else "CLOSED"
                lines.append(f"{prefix}  IF {label}:")
                trace(c["NextAction"], indent + 2)

        elif atype == "InvokeLambdaFunction":
            arn = params.get("LambdaFunctionARN", params.get("LambdaFunctionArn", ""))
            name = arn.split(":")[-1] if arn else "?"
            lines.append(f"{prefix}CALL LAMBDA: {name}")
            if trans.get("NextAction"):
                trace(trans["NextAction"], indent)
            for e in trans.get("Errors", []):
                lines.append(f"{prefix}  IF Lambda error:")
                trace(e["NextAction"], indent + 2)

        elif atype == "UpdateContactTargetQueue":
            lines.append(f"{prefix}SET QUEUE")
            if trans.get("NextAction"):
                trace(trans["NextAction"], indent)

        elif atype == "TransferContactToQueue":
            lines.append(f"{prefix}TRANSFER TO QUEUE")

        elif atype == "DisconnectParticipant":
            lines.append(f"{prefix}DISCONNECT")

        elif atype == "UpdateContactAttributes":
            lines.append(f"{prefix}SET ATTRIBUTE")
            if trans.get("NextAction"):
                trace(trans["NextAction"], indent)

        else:
            if trans.get("NextAction"):
                trace(trans["NextAction"], indent)

    trace(start_id)
    return "\n".join(lines)
