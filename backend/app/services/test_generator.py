"""Test Case Generator — Full pipeline following the architecture doc.

Phase 1: Extract + Enrich (flow_context.py — already built)
Phase 2: LLM Call 1 (Flow Understanding) + LLM Call 2 (Path Discovery)
Phase 3: Per-path test case generation
Phase 4: Validation + retry
"""

import json
import logging
import uuid
from app.services.flow_context import gather_flow_context
from app.services.bedrock_service import invoke_claude
from app.services.testcase_service import normalize_observations, convert_to_connect_content

log = logging.getLogger("teststudio.generator")


# ============================================================
# SYSTEM PROMPT — shared across all LLM calls
# ============================================================

SYSTEM_PROMPT = """You are an Amazon Connect testing expert.
You understand Contact Flow JSON structure, the Connect Testing Language,
and how the simulation engine works.
Always output valid JSON. No markdown code fences."""


# ============================================================
# STEP 4: LLM Call 1 — Flow Understanding
# ============================================================

def understand_flow(rich_context: dict) -> dict:
    """Make the LLM deeply understand every block in the flow."""
    log.info("Step 4: LLM understanding flow...")

    # Pre-build JSON to avoid f-string brace issues
    lambdas_str = json.dumps([{"name": l["name"], "arn": l.get("arn",""), "source_code": l.get("source_code","")[:500]} for l in rich_context.get('lambdas', [])], indent=2)
    hours_str = json.dumps(rich_context.get('hours_of_operation', []), indent=2)
    queues_str = json.dumps(rich_context.get('queues', []), indent=2)

    prompt = f"""Analyze this Amazon Connect Contact Flow and produce a FLOW UNDERSTANDING MAP.

## FLOW MAP (human-readable):
{rich_context['flow_map']}

## FLOW JSON (complete):
{json.dumps(rich_context['flow_json'], indent=2)}

## MESSAGES (all MessageParticipant texts):
{json.dumps(rich_context['messages'], indent=2)}

## MENUS (all GetParticipantInput with DTMF options and routes):
{json.dumps(rich_context['menus'], indent=2)}

## LAMBDAS (with source code):
{lambdas_str}

## HOURS OF OPERATION:
{hours_str}

## QUEUES:
{queues_str}

For EVERY block in the flow, identify:
1. block ID and type
2. What it does in plain English
3. Whether it produces an OBSERVABLE EVENT (customer hears something)
4. If observable: the EXACT text that will be played
5. All branches (success, error, timeout, each DTMF option)
6. For Lambda: what the function returns
7. For menus: each DTMF option and where it leads

Return a JSON object:
{{
  "flowName": "string",
  "entryBlockId": "string",
  "blocks": [
    {{
      "id": "string",
      "type": "string",
      "description": "string",
      "observable": true/false,
      "observableText": "exact text played or null",
      "branches": [
        {{"name": "string", "condition": "string", "nextBlockId": "string"}}
      ]
    }}
  ]
}}"""

    response = invoke_claude(SYSTEM_PROMPT, prompt, max_tokens=6000)
    return _parse_json(response)


# ============================================================
# STEP 5: LLM Call 2 — Path Discovery
# ============================================================

def discover_paths(flow_understanding: dict) -> dict:
    """Discover every execution path through the flow."""
    log.info("Step 5: LLM discovering paths...")

    prompt = f"""Given this Flow Understanding Map, find EVERY possible execution path.

{json.dumps(flow_understanding, indent=2)}

A PATH is a sequence of blocks from entry to end, following one set of branch choices.

Rules:
1. Start from entryBlockId
2. At each branch point, create a SEPARATE path for each option
3. Record blocks in EXACT execution order
4. A path ends at Disconnect or Transfer
5. For Lambda: create paths for success AND error
6. For DTMF menu: create a path for EACH option + invalid + timeout
7. Each path must be unique and complete

Return JSON:
{{
  "totalPaths": number,
  "paths": [
    {{
      "pathId": "path-1",
      "pathName": "descriptive name",
      "pathType": "HAPPY_PATH|ERROR_PATH|TIMEOUT_PATH|INVALID_INPUT",
      "orderedBlockIds": ["id1", "id2", "id3"],
      "description": "step by step what happens"
    }}
  ]
}}"""

    response = invoke_claude(SYSTEM_PROMPT, prompt, max_tokens=6000)
    result = _parse_json(response)
    paths = result.get("paths", [])
    log.info(f"  Found {len(paths)} paths")
    for p in paths:
        log.info(f"    [{p.get('pathType','?')}] {p.get('pathName','?')}")
    return result


# ============================================================
# STEP 6: Per-Path Test Case Generation
# ============================================================

def generate_test_for_path(path: dict, flow_understanding: dict, rich_context: dict, channel: str = "VOICE_CALL") -> dict:
    """Generate one test case for a single execution path."""
    log.info(f"Step 6: Generating test for path '{path.get('pathName', '?')}'")

    # Get block details for blocks in this path
    block_map = {b["id"]: b for b in flow_understanding.get("blocks", [])}
    path_blocks = []
    for bid in path.get("orderedBlockIds", []):
        if bid in block_map:
            path_blocks.append(block_map[bid])

    # Get the observable blocks in order
    observable_blocks = [b for b in path_blocks if b.get("observable")]

    # Build overrideable resources info
    lambdas_info = json.dumps([{"name": l.get("name",""), "arn": l.get("arn","")} for l in rich_context.get('lambdas', [])], indent=2)
    hours_info = json.dumps([{"name": h.get("name",""), "arn": h.get("arn","")} for h in rich_context.get('hours_of_operation', [])], indent=2)

    prompt = f"""Generate a test case for this specific path through an Amazon Connect flow.

## PATH:
Name: {path.get('pathName', '')}
Type: {path.get('pathType', '')}
Description: {path.get('description', '')}
Block order: {json.dumps(path.get('orderedBlockIds', []))}

## BLOCKS IN THIS PATH (in execution order):
{json.dumps(path_blocks, indent=2)}

## FLOW MESSAGES (all messages in the flow):
{json.dumps(rich_context['messages'], indent=2)}

## MENUS (DTMF options):
{json.dumps(rich_context['menus'], indent=2)}

## LAMBDA FUNCTIONS (with ARNs for mocking):
{lambdas_info}

## HOURS OF OPERATION (with ARNs for mocking):
{hours_info}

## PROVEN PATTERN (MUST FOLLOW EXACTLY):

### Pattern A: Happy path with DTMF (3 observations):
Obs 1: TestInitiated (no actions)
Obs 2: MessageReceived (short menu keyword) + SendInstruction (DTMF)
Obs 3: MessageReceived (short response keyword) + TestControl EndTest

### Pattern B: Path without DTMF (2 observations):
Obs 1: TestInitiated (no actions)
Obs 2: MessageReceived (keyword) + TestControl EndTest

### Pattern C: Error/mock path with DTMF (3-4 observations):
Obs 1: TestInitiated + OverrideSystemBehavior action (mock the resource)
Obs 2: MessageReceived (short menu keyword) + SendInstruction (DTMF)
Obs 3: MessageReceived (short error keyword) + TestControl EndTest

### Pattern D: Error/mock path without DTMF (2 observations):
Obs 1: TestInitiated + OverrideSystemBehavior action (mock the resource)
Obs 2: MessageReceived (keyword) + TestControl EndTest

## OVERRIDE RULE (CRITICAL):

ONLY use OverrideSystemBehavior for these block types:
  CheckHoursOfOperation — to mock hours as OutOfHour or Error
  InvokeLambdaFunction — to mock Lambda as Error

NEVER use OverrideSystemBehavior for:
  MessageParticipant — NOT mockable
  UpdateContactTargetQueue — NOT mockable
  GetParticipantInput — NOT mockable

For error paths that go through unsupported block types (MessageParticipant, Queue errors),
do NOT add any override. Just observe what the flow actually plays.

When to add an override:
- Path branches at CheckHoursOfOperation to Closed/Error → mock hours
- Path branches at InvokeLambdaFunction to Error → mock Lambda
- All other error paths → NO override, just observe

Place the OverrideSystemBehavior action in Interaction 1 (TestInitiated) Actions array.

### Override for Hours (OutOfHour):
{{
  "Identifier": "override-hours",
  "Type": "OverrideSystemBehavior",
  "Parameters": {{
    "Behavior": {{
      "Type": "FlowAction",
      "Properties": {{
        "ActionType": "CheckHoursOfOperation",
        "ActionParameters": {{
          "HoursOfOperationId": "<hours ARN from list above>"
        }},
        "Strategy": {{
          "Type": "MockResponse",
          "Response": {{
            "Type": "ExecutionResult",
            "ExecutionResult": {{ "Value": "OutOfHour" }}
          }}
        }}
      }}
    }}
  }},
  "Transitions": {{}}
}}

### Override for Hours (Error):
{{
  "Identifier": "override-hours-err",
  "Type": "OverrideSystemBehavior",
  "Parameters": {{
    "Behavior": {{
      "Type": "FlowAction",
      "Properties": {{
        "ActionType": "CheckHoursOfOperation",
        "ActionParameters": {{
          "HoursOfOperationId": "<hours ARN from list above>"
        }},
        "Strategy": {{
          "Type": "MockResponse",
          "Response": {{ "Type": "Error" }}
        }}
      }}
    }}
  }},
  "Transitions": {{}}
}}

### Override for Lambda Error:
{{
  "Identifier": "override-lambda",
  "Type": "OverrideSystemBehavior",
  "Parameters": {{
    "Behavior": {{
      "Type": "FlowAction",
      "Properties": {{
        "ActionType": "InvokeLambdaFunction",
        "ActionParameters": {{
          "LambdaFunctionARN": "<lambda ARN from list above>"
        }},
        "Strategy": {{
          "Type": "MockResponse",
          "Response": {{ "Type": "Error" }}
        }}
      }}
    }}
  }},
  "Transitions": {{}}
}}

## CRITICAL RULES:
1. NEVER include welcome/greeting messages as observations — SKIP them
2. NEVER include passive observations (MessageReceived with no action)
3. Every MessageReceived MUST have either SendInstruction OR TestControl
4. Use SHORT keywords (1-3 words) from the ACTUAL message text in the flow
5. For response keywords: use the FIRST 3-4 distinctive words of the actual message
6. For menu keywords: use words from option descriptions, NOT "Press 1"
7. DTMF Value must be a string
8. MatchingCriteria: {{"Type": "Similarity"}}
9. MAX 4 observations total

## KEYWORD RULE:
Use the FIRST 3-4 distinctive words of the actual message.
Example: "Thank you for your feedback. Recorded." → keyword: "Thank you for your feedback"
NEVER combine words from different sentences into a new phrase.

## FORMAT:
Observation: {{
  "Identifier": "Interaction N",
  "Event": {{ "Identifier": "evt-N", "Type": "TestInitiated|MessageReceived", "Actor": "System",
    "Properties": {{ "MatchingCriteria": {{"Type": "Similarity"}}, "Text": "keyword" }} }},
  "Actions": [ {{ "Identifier": "act-N", "Type": "SendInstruction|TestControl|OverrideSystemBehavior", "Parameters": {{...}}, "Transitions": {{}} }} ],
  "Transitions": {{"NextObservations": ["Interaction N+1"]}}
}}

SendInstruction: {{"Actor": "Customer", "Instruction": {{"Type": "DtmfInput", "Properties": {{"Value": "1"}}}}}}
TestControl: {{"ActionType": "TestControl", "Command": {{"Type": "EndTest"}}}}

Return ONLY a JSON object:
{{
  "name": "test case name",
  "description": "what this tests",
  "priority": "P1|P2|P3",
  "type": "happy_path|error|timeout|invalid_input",
  "observations": [array of observation objects — MAX 4]
}}

No markdown. No code fences."""

    response = invoke_claude(SYSTEM_PROMPT, prompt, max_tokens=4000)
    result = _parse_json(response)

    # Ensure observations exist
    if "observations" not in result:
        result["observations"] = []
    if not result.get("name"):
        result["name"] = path.get("pathName", "Unnamed Test")
    if not result.get("description"):
        result["description"] = path.get("description", "")

    # Fix observation numbering — ensure sequential Interaction 1, 2, 3...
    obs = result.get("observations", [])
    for i, o in enumerate(obs):
        old_id = o.get("Identifier", "")
        new_id = f"Interaction {i + 1}"
        o["Identifier"] = new_id
        # Update transitions in all observations that reference old_id
        for other in obs:
            next_obs = other.get("Transitions", {}).get("NextObservations", [])
            if old_id in next_obs:
                idx = next_obs.index(old_id)
                next_obs[idx] = new_id
    # Re-chain transitions sequentially
    for i in range(len(obs) - 1):
        obs[i]["Transitions"] = {"NextObservations": [f"Interaction {i + 2}"]}
    if obs:
        obs[-1]["Transitions"] = {}
    result["observations"] = obs

    log.info(f"  Generated {len(obs)} observations")
    return result


# ============================================================
# STEP 7: Validator
# ============================================================

def fix_menu_keywords(test_case: dict, rich_context: dict):
    """Post-process: replace full menu text with unique short keyword.

    Connect's Similarity matching matches the FIRST message that's similar.
    If the menu text contains words also in the welcome message, it matches wrong.
    Fix: use a keyword from the menu that does NOT appear in earlier messages.
    """
    obs = test_case.get("observations", [])
    messages = rich_context.get("messages", [])
    menus = rich_context.get("menus", [])

    if not menus:
        return

    # Get all message texts before the menu (welcome etc.)
    menu_ids = {m["id"] for m in menus}
    pre_menu_texts = " ".join(m["text"].lower() for m in messages if m["id"] not in menu_ids)

    for menu in menus:
        menu_text = menu.get("prompt_text", "")
        if not menu_text:
            continue

        # Find unique keywords from menu text
        menu_words = menu_text.lower().split()
        # Try 2-3 word phrases from the menu options part
        for opt in menu.get("options", []):
            leads_to = opt.get("leads_to", "").lower()
            # Extract 2-3 word phrase from what each option leads to
            words = leads_to.split()[:3]
            keyword = " ".join(words)
            if keyword and keyword not in pre_menu_texts:
                # Found unique keyword — replace in observations
                for o in obs:
                    event_text = (o.get("Event", {}).get("Properties", {}) or {}).get("Text", "")
                    if event_text and menu_text[:20].lower() in event_text.lower():
                        o["Event"]["Properties"]["Text"] = keyword
                        break
                break

        # Fallback: use "service status" or similar from option descriptions
        if not any(True for opt in menu.get("options", []) if opt.get("leads_to")):
            # Use last 3 words of menu text as keyword
            words = menu_text.split()[-4:-1]
            keyword = " ".join(words)
            for o in obs:
                event_text = (o.get("Event", {}).get("Properties", {}) or {}).get("Text", "")
                if event_text and menu_text[:20].lower() in event_text.lower():
                    o["Event"]["Properties"]["Text"] = keyword
                    break


def _strip_welcome_observations(test_case: dict, rich_context: dict):
    """Remove passive observations before the first DTMF/action observation.

    Structural approach — no hardcoded text keywords.
    Works for ANY flow regardless of welcome message wording.
    Strips any pure MessageReceived with no actions that appears before
    the first observation that actually does something (SendInstruction / EndTest).
    """
    obs = test_case.get("observations", [])
    if len(obs) <= 2:
        return

    new_obs = []
    found_first_action_obs = False

    for o in obs:
        event_type = o.get("Event", {}).get("Type", "")
        actions = o.get("Actions", [])
        has_send = any(a.get("Type") == "SendInstruction" for a in actions)
        has_end = any(a.get("Type") == "TestControl" for a in actions)

        # Always keep TestInitiated
        if event_type == "TestInitiated":
            new_obs.append(o)
            continue

        # Once we've seen the first obs with an action, keep everything after it
        if found_first_action_obs:
            new_obs.append(o)
            continue

        # Has a real action -> keep it, mark that we've passed the passive zone
        if has_send or has_end:
            found_first_action_obs = True
            new_obs.append(o)
            continue

        # Pure passive MessageReceived before first action -> STRIP (welcome/greeting)
        text = (o.get("Event", {}).get("Properties", {}) or {}).get("Text", "")
        log.info(f"  Stripping pre-action observation: '{text[:60]}'")

    # Re-chain transitions sequentially
    for i in range(len(new_obs) - 1):
        new_obs[i]["Transitions"] = {
            "NextObservations": [new_obs[i + 1].get("Identifier", f"Interaction {i+2}")]
        }
    if new_obs:
        new_obs[-1]["Transitions"] = {}

    test_case["observations"] = new_obs


def validate_test_case(test_case: dict) -> list[str]:
    """Validate a generated test case. Returns list of errors (empty = valid)."""
    errors = []
    obs = test_case.get("observations", [])

    if not obs:
        errors.append("No observations generated")
        return errors

    # Check first observation is TestInitiated
    first_event = obs[0].get("Event", {}).get("Type", "")
    if first_event != "TestInitiated":
        errors.append(f"First observation must be TestInitiated, got {first_event}")

    # Check last observation has EndTest
    last_actions = obs[-1].get("Actions", [])
    has_end_test = any(a.get("Type") == "TestControl" for a in last_actions)
    if not has_end_test:
        errors.append("Last observation must have TestControl EndTest action")

    # Check no invalid event types
    for o in obs:
        event_type = o.get("Event", {}).get("Type", "")
        if event_type not in ("TestInitiated", "MessageReceived"):
            errors.append(f"Invalid event type: {event_type}")

    # Check no FlowActionStarted (OverrideSystemBehavior is allowed for mocking)
    for o in obs:
        for a in o.get("Actions", []):
            if a.get("Type") == "FlowActionStarted":
                errors.append("FlowActionStarted not allowed")

    # Check DTMF values are strings
    for o in obs:
        for a in o.get("Actions", []):
            if a.get("Type") == "SendInstruction":
                inst = a.get("Parameters", {}).get("Instruction", {})
                val = inst.get("Properties", {}).get("Value")
                if val is not None and not isinstance(val, str):
                    errors.append(f"DTMF Value must be string, got {type(val)}")

    return errors


# ============================================================
# ORCHESTRATOR — ties everything together
# ============================================================

def generate_full_test_suite(instance_id: str, flow_id: str, channel: str = "VOICE_CALL") -> dict:
    """Full pipeline: extract → understand → discover paths → generate tests → validate.

    Returns dict with test_cases list and coverage report.
    """
    log.info(f"=== STARTING FULL TEST SUITE GENERATION ===")
    log.info(f"Instance: {instance_id}, Flow: {flow_id}, Channel: {channel}")

    # PHASE 1: Extract + Enrich
    log.info("Phase 1: Extracting flow context...")
    rich_context = gather_flow_context(instance_id, flow_id)
    log.info(f"  Flow: {rich_context['flow_name']} | {rich_context['total_actions']} actions")

    # PHASE 2: Understand + Discover
    log.info("Phase 2: AI analyzing flow...")
    flow_understanding = understand_flow(rich_context)
    path_discovery = discover_paths(flow_understanding)
    paths = path_discovery.get("paths", [])
    log.info(f"  {len(paths)} paths discovered")

    # PHASE 3: Generate per path
    log.info("Phase 3: Generating test cases per path...")
    test_cases = []
    for i, path in enumerate(paths):
        log.info(f"  [{i+1}/{len(paths)}] {path.get('pathName', '?')}")
        test_case = generate_test_for_path(path, flow_understanding, rich_context, channel)

        # Strip welcome/passive observations (safety net)
        _strip_welcome_observations(test_case, rich_context)

        # Fix menu keywords to avoid similarity matching issues
        fix_menu_keywords(test_case, rich_context)

        # PHASE 4: Validate
        errors = validate_test_case(test_case)
        if errors:
            log.warning(f"    Validation errors: {errors}")
            # Auto-fix common issues
            obs = test_case.get("observations", [])
            if obs:
                # Fix: add EndTest to last observation if missing
                if not any(a.get("Type") == "TestControl" for a in obs[-1].get("Actions", [])):
                    obs[-1]["Actions"].append({
                        "Identifier": str(uuid.uuid4()),
                        "Type": "TestControl",
                        "Parameters": {"ActionType": "TestControl", "Command": {"Type": "EndTest"}},
                        "Transitions": {}
                    })
                # Fix: ensure first is TestInitiated
                if obs[0].get("Event", {}).get("Type") != "TestInitiated":
                    obs.insert(0, {
                        "Identifier": "Interaction 0",
                        "Event": {"Identifier": str(uuid.uuid4()), "Type": "TestInitiated", "Actor": "System", "Properties": {}},
                        "Actions": [],
                        "Transitions": {"NextObservations": [obs[0].get("Identifier", "Interaction 1")]}
                    })
                test_case["observations"] = obs

            # Re-validate
            errors = validate_test_case(test_case)
            if errors:
                log.error(f"    Still invalid after fix: {errors}")
                test_case["validation_errors"] = errors

        test_case["id"] = str(uuid.uuid4())
        test_case["source"] = "ai_auto"
        test_case["channel"] = channel
        test_case["path_id"] = path.get("pathId", "")
        test_case["path_type"] = path.get("pathType", "")
        test_cases.append(test_case)

    log.info(f"=== COMPLETE: {len(test_cases)} test cases generated ===")

    return {
        "flow_name": rich_context["flow_name"],
        "flow_id": flow_id,
        "instance_id": instance_id,
        "total_paths": len(paths),
        "total_test_cases": len(test_cases),
        "test_cases": test_cases,
        "flow_understanding": flow_understanding,
        "paths": paths,
    }


# ============================================================
# Helpers
# ============================================================

def _parse_json(response: str) -> dict:
    """Parse LLM JSON response, handling markdown fences."""
    text = response.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Try to find JSON object or array
        for start_char, end_char in [("{", "}"), ("[", "]")]:
            start = text.find(start_char)
            end = text.rfind(end_char) + 1
            if start >= 0 and end > start:
                try:
                    return json.loads(text[start:end])
                except json.JSONDecodeError:
                    continue

    log.error(f"Failed to parse LLM response: {text[:200]}")
    return {"error": "Failed to parse", "raw": text[:500]}
