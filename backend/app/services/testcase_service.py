"""Test case service — create, execute, and retrieve results via Connect simulation APIs."""

import json
import logging
import uuid
import time

log = logging.getLogger("teststudio.connect")
import boto3
from app.config import AWS_REGION


def get_client(region: str = None):
    return boto3.client("connect", region_name=region or AWS_REGION)


def normalize_observations(raw_observations: list[dict]) -> list[dict]:
    """Normalize AI-generated observations to match exact Connect format.

    Fixes common AI output mismatches:
    - MatchingCriteria must be {"Type": "Similarity"} inside Properties (not top-level string)
    - DTMF Value must be a string (not int)
    - Remove "Usage" field (not used in Connect console format)
    - Empty Transitions must be {} not {"NextObservations": []}
    - Event.Identifier must exist (generate UUID if missing)
    - Action.Identifier must exist
    - SendInstruction: Actor goes inside Parameters only
    - Remove "ActionType" from SendInstruction Parameters
    """
    # Filter out observations with invalid/problematic event types
    # FlowActionStarted requires exact ActionParameters with ARNs — strip it and merge actions into previous
    valid_events = {"TestInitiated", "MessageReceived"}

    normalized = []
    for obs in raw_observations:
        event = obs.get("Event", {})
        event_type = event.get("Type", "TestInitiated")

        # Skip or merge observations with invalid event types (e.g. TestCompleted)
        if event_type not in valid_events:
            # Move any EndTest actions to the previous observation
            for action in obs.get("Actions", []):
                if action.get("Type") == "TestControl" and normalized:
                    normalized[-1]["Actions"].append(action)
            continue

        n_obs = {
            "Identifier": obs.get("Identifier", f"Interaction {len(normalized) + 1}"),
        }

        n_event = {
            "Type": event_type,
            "Actor": event.get("Actor", "System"),
            "Identifier": event.get("Identifier", str(uuid.uuid4())),
        }

        props = event.get("Properties", {})
        n_props = {}

        # Fix MatchingCriteria — must be nested object inside Properties
        matching = event.get("MatchingCriteria") or props.get("MatchingCriteria")
        if matching:
            if isinstance(matching, str):
                n_props["MatchingCriteria"] = {"Type": matching}
            elif isinstance(matching, dict):
                n_props["MatchingCriteria"] = matching

        # Copy Text
        if "Text" in props:
            n_props["Text"] = props["Text"]

        # Copy ActionType for FlowActionStarted
        if "ActionType" in props:
            n_props["ActionType"] = props["ActionType"]
        if "ActionParameters" in props:
            n_props["ActionParameters"] = props["ActionParameters"]

        if n_event["Type"] == "TestInitiated":
            n_props = {}

        n_event["Properties"] = n_props
        n_obs["Event"] = n_event

        # Actions
        n_actions = []
        for action in obs.get("Actions", []):
            n_action = {
                "Identifier": action.get("Identifier", str(uuid.uuid4())),
                "Type": action.get("Type", ""),
            }

            params = action.get("Parameters", {})

            if n_action["Type"] == "SendInstruction":
                instruction = params.get("Instruction", {})
                inst_type = instruction.get("Type", "DtmfInput")

                # Only allow valid instruction types
                if inst_type not in ("DtmfInput", "TextInput"):
                    # Skip invalid SendInstruction (e.g. "Wait")
                    continue

                inst_props = instruction.get("Properties", {})
                if "Value" in inst_props:
                    inst_props["Value"] = str(inst_props["Value"])

                n_action["Parameters"] = {
                    "Actor": params.get("Actor", action.get("Actor", "Customer")),
                    "Instruction": {
                        "Type": inst_type,
                        "Properties": inst_props,
                    },
                }

            elif n_action["Type"] == "Assert":
                n_action["Parameters"] = {
                    "Namespace": params.get("Namespace", ""),
                    "Operator": params.get("Operator", "Equals"),
                    "Operand": params.get("Operand", ""),
                }

            elif n_action["Type"] == "TestControl":
                n_action["Parameters"] = {
                    "ActionType": "TestControl",
                    "Command": params.get("Command", {"Type": "EndTest"}),
                }

            elif n_action["Type"] == "OverrideSystemBehavior":
                # Only allow supported mock types: CheckHoursOfOperation, InvokeLambdaFunction
                behavior = params.get("Behavior", {})
                action_type = behavior.get("Type", "")
                props = behavior.get("Properties", {})
                mock_action = props.get("ActionType", "")
                if mock_action in ("CheckHoursOfOperation", "InvokeLambdaFunction"):
                    n_action["Parameters"] = params
                else:
                    log.warning(f"Stripping unsupported OverrideSystemBehavior for {mock_action}")
                    continue

            else:
                n_action["Parameters"] = params

            # Transitions for actions
            n_action["Transitions"] = action.get("Transitions", {})
            if n_action["Transitions"].get("NextAction") == "":
                n_action["Transitions"] = {}

            n_actions.append(n_action)

        # Fix Assert NextAction references — must point to actions within THIS observation
        action_ids_in_obs = {a["Identifier"] for a in n_actions}
        for a in n_actions:
            next_act = a.get("Transitions", {}).get("NextAction", "")
            if next_act and next_act not in action_ids_in_obs:
                a["Transitions"] = {}

        n_obs["Actions"] = n_actions

        # Store raw transitions (will fix references after filtering)
        n_obs["_raw_transitions"] = obs.get("Transitions", {})
        normalized.append(n_obs)

    # Fix transitions: re-chain sequentially and remove invalid references
    valid_ids = {o["Identifier"] for o in normalized}
    for i, obs in enumerate(normalized):
        raw_trans = obs.pop("_raw_transitions", {})
        next_obs = raw_trans.get("NextObservations", [])
        # Filter to only valid observation IDs
        next_obs = [n for n in next_obs if n in valid_ids]

        if next_obs:
            obs["Transitions"] = {"NextObservations": next_obs}
        elif i < len(normalized) - 1:
            # Auto-chain to next observation if no explicit transition
            obs["Transitions"] = {"NextObservations": [normalized[i + 1]["Identifier"]]}
        else:
            obs["Transitions"] = {}

    return normalized


def convert_to_connect_content(observations: list[dict]) -> str:
    """Convert observation list to Connect Testing Language Content JSON string.

    Normalizes AI output and wraps in Connect console format (Version 2019-10-30).
    """
    # Normalize AI-generated observations to exact Connect format
    normalized = normalize_observations(observations)

    # Build ActionMetadata with positions for the visual editor
    action_metadata = {}
    x_pos = 252
    for obs in normalized:
        event_id = obs.get("Event", {}).get("Identifier", "")
        if event_id:
            action_metadata[event_id] = {"position": {"x": x_pos, "y": 139.2}}
            x_pos += 224
        for action in obs.get("Actions", []):
            aid = action.get("Identifier", "")
            if aid:
                action_metadata[aid] = {"position": {"x": x_pos, "y": 139.2}}
                x_pos += 224

    # Build Annotations (cluster groups)
    annotations = []
    for i, obs in enumerate(normalized):
        event_id = obs.get("Event", {}).get("Identifier", "")
        action_ids = [event_id] if event_id else []
        action_ids += [a.get("Identifier", "") for a in obs.get("Actions", []) if a.get("Identifier")]

        next_obs = obs.get("Transitions", {}).get("NextObservations", [])
        junction = [str(uuid.uuid4())] if next_obs else []

        annotations.append({
            "type": "cluster",
            "id": str(uuid.uuid4()),
            "content": "",
            "actionId": "",
            "isFolded": False,
            "position": {"x": 280 + (i * 500), "y": 110},
            "size": {"width": 450, "height": 273},
            "clusterProfile": {
                "name": obs.get("Identifier", f"Interaction {i+1}"),
                "actionIds": action_ids,
                "style": "grid",
                "clusterJunction": junction,
                "locked": True,
            },
        })

    content = {
        "Version": "2019-10-30",
        "Metadata": {
            "entryPointPosition": {"x": 40, "y": 40},
            "ActionMetadata": action_metadata,
            "Annotations": annotations,
            "StartAction": "",
        },
        "Observations": normalized,
    }
    return json.dumps(content)


def build_observations_from_steps(steps: list[dict]) -> list[dict]:
    """Convert simple step definitions into Connect Testing Language Observations.

    Takes user-friendly steps and builds the full Observation structure
    with proper Events, Actions, Usage, and Transitions (chained sequentially).
    """
    observations = []

    for i, step in enumerate(steps):
        obs_id = step.get("id", f"step_{i}")
        obs = {
            "Identifier": obs_id,
            "Usage": {"Type": "EXACTLY"},
            "Actions": [],
            "Transitions": {"NextObservations": []},
        }

        step_type = step.get("type", "")

        if step_type == "test_initiated":
            obs["Event"] = {
                "Identifier": f"event_{obs_id}",
                "Type": "TestInitiated",
                "Actor": "System",
                "Properties": {},
            }

        elif step_type == "message_received":
            obs["Event"] = {
                "Identifier": f"event_{obs_id}",
                "Type": "MessageReceived",
                "Actor": "System",
                "Properties": {
                    "Text": step.get("text", ""),
                },
                "MatchingCriteria": step.get("matching", "Similarity"),
            }

        elif step_type == "flow_action_started":
            props = {"ActionType": step.get("action_type", "")}
            if step.get("action_parameters"):
                props["ActionParameters"] = step["action_parameters"]
            obs["Event"] = {
                "Identifier": f"event_{obs_id}",
                "Type": "FlowActionStarted",
                "Actor": "System",
                "Properties": props,
            }

        elif step_type == "test_completed":
            obs["Event"] = {
                "Identifier": f"event_{obs_id}",
                "Type": "TestCompleted",
                "Actor": "System",
                "Properties": {},
            }

        # Add actions
        for j, action in enumerate(step.get("actions", [])):
            action_id = action.get("id", f"action_{obs_id}_{j}")
            act_type = action.get("type", "")

            if act_type == "send_dtmf":
                observations_action = {
                    "Identifier": action_id,
                    "Type": "SendInstruction",
                    "Actor": "Customer",
                    "Parameters": {
                        "ActionType": "SendInstruction",
                        "Actor": "Customer",
                        "Instruction": {
                            "Type": "DtmfInput",
                            "Properties": {"Value": action.get("value", "")},
                        },
                    },
                    "Transitions": {"NextAction": ""},
                }
                obs["Actions"].append(observations_action)

            elif act_type == "send_text":
                observations_action = {
                    "Identifier": action_id,
                    "Type": "SendInstruction",
                    "Actor": "Customer",
                    "Parameters": {
                        "ActionType": "SendInstruction",
                        "Actor": "Customer",
                        "Instruction": {
                            "Type": "TextInput",
                            "Properties": {"Value": action.get("value", "")},
                        },
                    },
                    "Transitions": {"NextAction": ""},
                }
                obs["Actions"].append(observations_action)

            elif act_type == "assert":
                next_action = action.get("next_action", "")
                observations_action = {
                    "Identifier": action_id,
                    "Type": "Assert",
                    "Parameters": {
                        "Namespace": action.get("namespace", ""),
                        "Operator": action.get("operator", "Equals"),
                        "Operand": action.get("operand", ""),
                    },
                    "Transitions": {"NextAction": next_action},
                }
                obs["Actions"].append(observations_action)

            elif act_type == "end_test":
                observations_action = {
                    "Identifier": action_id,
                    "Type": "TestControl",
                    "Parameters": {
                        "ActionType": "TestControl",
                        "Command": {"Type": "EndTest"},
                    },
                    "Transitions": {"NextAction": ""},
                }
                obs["Actions"].append(observations_action)

            elif act_type == "override":
                observations_action = {
                    "Identifier": action_id,
                    "Type": "OverrideSystemBehavior",
                    "Parameters": {
                        "ActionType": "OverrideSystemBehavior",
                        "Behavior": action.get("behavior", {}),
                    },
                    "Transitions": {"NextAction": ""},
                }
                obs["Actions"].append(observations_action)

        observations.append(obs)

    # Chain observations sequentially
    for i in range(len(observations) - 1):
        observations[i]["Transitions"]["NextObservations"] = [observations[i + 1]["Identifier"]]
    if observations:
        observations[-1]["Transitions"]["NextObservations"] = []

    return observations


def create_test_case(
    instance_id: str,
    name: str,
    flow_id: str,
    channel: str,
    observations: list[dict],
    description: str = "",
    source_phone: str = None,
    destination_phone: str = None,
    status: str = "PUBLISHED",
    region: str = None,
) -> dict:
    """Create a test case in Connect using 2-step approach."""
    log.info(f"Creating test case '{name}' ({channel}) with {len(observations)} observations")
    client = get_client(region)
    content_str = convert_to_connect_content(observations)
    log.info(f"Content size: {len(content_str)} bytes")

    # Build entry point based on channel
    entry_point = {"Type": channel}
    if channel == "VOICE_CALL":
        entry_point["VoiceCallEntryPointParameters"] = {"FlowId": flow_id}
        # Auto-get source phone if not provided
        if not source_phone:
            try:
                instance_arn = f"arn:aws:connect:{region or AWS_REGION}:{client.meta.config.user_agent_extra}:instance/{instance_id}"
                phones = client.list_phone_numbers_v2(TargetArn=f"arn:aws:connect:{region or AWS_REGION}:039289871235:instance/{instance_id}")
                phone_list = phones.get("ListPhoneNumbersSummaryList", [])
                if phone_list:
                    source_phone = phone_list[0]["PhoneNumber"]
            except Exception:
                pass
        if source_phone:
            entry_point["VoiceCallEntryPointParameters"]["SourcePhoneNumber"] = source_phone
        if destination_phone:
            entry_point["VoiceCallEntryPointParameters"]["DestinationPhoneNumber"] = destination_phone
    else:  # CHAT
        entry_point["ChatEntryPointParameters"] = {"FlowId": flow_id}

    # Add unique suffix to avoid DuplicateResourceException
    unique_name = f"{name} [{uuid.uuid4().hex[:6]}]"

    try:
        # Step 1: Create as SAVED
        resp = client.create_test_case(
            InstanceId=instance_id,
            Name=unique_name,
            Description=description or f"Test case: {name}",
            Content=content_str,
            Status="SAVED",
        )
        test_case_id = resp.get("TestCaseId", "")

        if status == "PUBLISHED":
            # Step 2: Update to PUBLISHED with EntryPoint
            client.update_test_case(
                InstanceId=instance_id,
                TestCaseId=test_case_id,
                Name=unique_name,
                Description=description or f"Test case: {name}",
                Content=content_str,
                EntryPoint=entry_point,
                Status="PUBLISHED",
            )

        return {
            "test_case_id": test_case_id,
            "test_case_arn": resp.get("TestCaseArn", ""),
            "name": name,
            "status": status,
        }
    except Exception as e:
        error_msg = str(e)
        return {
            "test_case_id": "",
            "name": name,
            "status": "ERROR",
            "error": error_msg[:500],
        }


def list_test_cases(instance_id: str, region: str = None) -> list[dict]:
    """List all test cases for an instance."""
    client = get_client(region)
    try:
        resp = client.list_test_cases(InstanceId=instance_id)
        return resp.get("TestCases", [])
    except Exception as e:
        return [{"error": str(e)}]


def start_execution(instance_id: str, test_case_id: str, region: str = None) -> dict:
    """Start executing a test case."""
    client = get_client(region)
    try:
        kwargs = {
            "InstanceId": instance_id,
            "TestCaseId": test_case_id,
            "ClientToken": str(uuid.uuid4()),
        }
        resp = client.start_test_case_execution(**kwargs)
        return {
            "test_case_id": resp.get("TestCaseId", test_case_id),
            "execution_id": resp.get("TestCaseExecutionId", ""),
            "status": resp.get("Status", "INITIATED"),
        }
    except Exception as e:
        return {
            "test_case_id": test_case_id,
            "execution_id": "",
            "status": "ERROR",
            "error": str(e),
        }


def get_execution_summary(
    instance_id: str, test_case_id: str, execution_id: str, region: str = None
) -> dict:
    """Get execution summary with pass/fail counts."""
    client = get_client(region)
    try:
        resp = client.get_test_case_execution_summary(
            InstanceId=instance_id,
            TestCaseId=test_case_id,
            TestCaseExecutionId=execution_id,
        )
        obs = resp.get("ObservationSummary", {})
        return {
            "execution_id": execution_id,
            "status": resp.get("Status", ""),
            "start_time": resp.get("StartTime"),
            "end_time": resp.get("EndTime"),
            "observations_passed": obs.get("ObservationsPassed", 0),
            "observations_failed": obs.get("ObservationsFailed", 0),
            "total_observations": obs.get("TotalObservations", 0),
        }
    except Exception as e:
        return {"execution_id": execution_id, "status": "ERROR", "error": str(e)}


def get_execution_records(
    instance_id: str, test_case_id: str, execution_id: str, region: str = None
) -> list[dict]:
    """Get detailed execution records (step-by-step results)."""
    client = get_client(region)
    try:
        resp = client.list_test_case_execution_records(
            InstanceId=instance_id,
            TestCaseId=test_case_id,
            TestCaseExecutionId=execution_id,
        )
        return [
            {
                "observation_id": rec.get("ObservationId", ""),
                "status": rec.get("Status", ""),
                "record": rec.get("Record", ""),
                "timestamp": rec.get("Timestamp", 0),
            }
            for rec in resp.get("ExecutionRecords", [])
        ]
    except Exception as e:
        return [{"error": str(e)}]


def delete_test_case(instance_id: str, test_case_id: str, region: str = None):
    """Delete a test case from Connect (cleanup after execution)."""
    client = get_client(region)
    client.delete_test_case(InstanceId=instance_id, TestCaseId=test_case_id)


def list_executions(
    instance_id: str, test_case_id: str = None, region: str = None
) -> list[dict]:
    """List test case executions."""
    client = get_client(region)
    try:
        kwargs = {"InstanceId": instance_id}
        if test_case_id:
            kwargs["TestCaseId"] = test_case_id
        resp = client.list_test_case_executions(**kwargs)
        return resp.get("TestCaseExecutions", [])
    except Exception as e:
        return [{"error": str(e)}]
