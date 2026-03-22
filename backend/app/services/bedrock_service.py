"""Bedrock AI service — generate test cases using Claude via Amazon Bedrock."""

import json
import logging
import boto3
from app.config import BEDROCK_REGION, BEDROCK_MODEL_ID

log = logging.getLogger("teststudio.bedrock")


def get_client():
    return boto3.client("bedrock-runtime", region_name=BEDROCK_REGION)


def invoke_claude(system_prompt: str, user_prompt: str, max_tokens: int = 8000) -> str:
    """Invoke Claude on Bedrock and return the text response."""
    log.info(f"Calling Bedrock ({BEDROCK_MODEL_ID[:30]}...) max_tokens={max_tokens}")
    client = get_client()
    body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": max_tokens,
        "system": system_prompt,
        "messages": [
            {"role": "user", "content": user_prompt}
        ],
        "temperature": 0.3,
    }
    resp = client.invoke_model(
        modelId=BEDROCK_MODEL_ID,
        contentType="application/json",
        accept="application/json",
        body=json.dumps(body),
    )
    result = json.loads(resp["body"].read())
    text = result["content"][0]["text"]
    log.info(f"Bedrock response: {len(text)} chars")
    return text


# ---- System prompt for test generation ----

SYSTEM_PROMPT = """You are an Amazon Connect testing expert at P3fusion.
You generate test cases using the official Connect Testing Language (Version 2025-06-21).

## Connect Testing Language Schema

Each test case has an "observations" array. Each observation has:
- **Identifier**: unique string ID
- **Event**: what system event to wait for
- **Usage**: {"Type": "EXACTLY"}
- **Actions**: array of actions to perform when event is observed
- **Transitions**: {"NextObservations": ["next_obs_id"]} to chain observations

## Event Types
1. **TestInitiated** — first observation, triggered at test start
2. **MessageReceived** — system plays a prompt/message (use MatchingCriteria: "Similarity" or "Inclusion")
3. **FlowActionStarted** — system triggers a flow action (e.g., TransferContactToQueue)
4. **TestCompleted** — test finishes

## Action Types
1. **SendInstruction** — simulate customer input (DTMF or text)
2. **Assert** — validate attribute values (e.g., queue name)
3. **OverrideSystemBehavior** — mock Lambda, substitute HoursOfOperation
4. **TestControl** — end the test

## EXACT JSON Format for each observation:
```json
{
  "Identifier": "Interaction 1",
  "Event": {
    "Identifier": "uuid-for-event",
    "Type": "MessageReceived",
    "Actor": "System",
    "Properties": {
      "MatchingCriteria": {"Type": "Similarity"},
      "Text": "expected message"
    }
  },
  "Actions": [
    {
      "Identifier": "uuid-for-action",
      "Type": "SendInstruction",
      "Parameters": {
        "Actor": "Customer",
        "Instruction": {"Type": "DtmfInput", "Properties": {"Value": "1"}}
      },
      "Transitions": {}
    }
  ],
  "Transitions": {"NextObservations": ["next_observation_id"]}
}
```

## Assert example:
```json
{"Identifier": "check_queue", "Type": "Assert", "Parameters": {"Namespace": "$.Queue.Name", "Operator": "Equals", "Operand": "BillingQueue"}, "Transitions": {"NextAction": "end_test"}}
```

## TestControl (end test):
```json
{"Identifier": "end_test", "Type": "TestControl", "Parameters": {"ActionType": "TestControl", "Command": {"Type": "EndTest"}}, "Transitions": {}}
```

## CRITICAL FORMAT RULES:
- MatchingCriteria MUST be nested inside Properties as {"Type": "Similarity"} NOT a top-level string
- DTMF Value MUST be a string like "1" not integer 1
- Do NOT include "Usage" field
- Empty Transitions should be {} not {"NextObservations": []}
- SendInstruction Parameters should have "Actor" inside Parameters, NOT at top level
- Use "Interaction N" naming for Observation Identifiers

## THINGS YOU MUST NOT DO:
- Do NOT use "TestCompleted" event type — only TestInitiated, MessageReceived, FlowActionStarted
- Do NOT use "Wait" instruction type — only DtmfInput and TextInput are valid
- Do NOT reference Assert NextAction across different observations
- Do NOT use OverrideSystemBehavior — tests run against real resources, no mocking needed
- Do NOT use FlowActionStarted — only use TestInitiated and MessageReceived event types

## Rules
1. First observation MUST have Event Type "TestInitiated"
2. EVERY test case MUST end with TestControl EndTest in the LAST observation
3. If testing queue transfer, put EndTest in the SAME observation as FlowActionStarted TransferContactToQueue
4. Chain observations via Transitions.NextObservations (last one has Transitions: {})
5. For DTMF: observe the menu prompt (MessageReceived), then SendInstruction with DtmfInput
6. For text/chat: use TextInput instead of DtmfInput
7. Each test case is independent and self-contained
8. MatchingCriteria must be "Similarity" or "Inclusion"

Always output valid JSON."""


def generate_definitions(flow_name: str, flow_analysis: dict, channel: str = "VOICE_CALL") -> list[dict]:
    """Step 1 only: Generate test case definitions (fast, ~10s). No observations."""
    log.info(f"Generating definitions for flow '{flow_name}' ({channel})")
    step1_prompt = f"""Analyze this Amazon Connect contact flow and list ALL test cases needed for FULL COVERAGE.

## Flow: {flow_name}
## Channel: {channel}
## Decision points: {json.dumps(flow_analysis['decision_points'])}
## Lambdas: {json.dumps([{"name": l["name"]} for l in flow_analysis.get("lambdas", [])])}
## Queues: {json.dumps([{"name": q["name"]} for q in flow_analysis.get("queues", [])])}
## Prompts: {json.dumps(flow_analysis['prompts'])}
## Block types: {json.dumps(flow_analysis['block_types'])}

Generate a JSON array of test case definitions. Each should have:
- name: descriptive test name
- description: what this test validates
- priority: P1 (happy path), P2 (error), P3 (edge case)
- type: happy_path, error, boundary, or edge_case
- scenario: step-by-step description

Return ONLY a JSON array. No markdown. No observations field."""

    response = invoke_claude(SYSTEM_PROMPT, step1_prompt, max_tokens=4000)
    defs = _parse_test_cases(response)
    log.info(f"Generated {len(defs)} test case definitions")
    for d in defs:
        log.info(f"  [{d.get('priority','?')}] {d.get('name','?')}")
    return defs


def generate_observations_for_definition(flow_name: str, flow_analysis: dict, definition: dict, channel: str = "VOICE_CALL") -> list[dict]:
    """Step 2: Generate observations for a single test case definition."""
    log.info(f"Generating observations for: '{definition.get('name', '?')}'")

    lambdas_ctx = json.dumps([{"name": l["name"], "arn": l["arn"]} for l in flow_analysis.get("lambdas", [])])
    queues_ctx = json.dumps([{"name": q["name"], "arn": q.get("arn", "")} for q in flow_analysis.get("queues", [])])
    hop_ctx = json.dumps(flow_analysis.get("hours_of_operation", []))

    obs_prompt = f"""Generate the observations array for this test case on flow "{flow_name}" (channel: {channel}).

## Test Case: {definition.get('name', '')}
## Scenario: {definition.get('scenario', definition.get('description', ''))}
## Flow context:
- Decision points: {json.dumps(flow_analysis['decision_points'])}
- Prompts: {json.dumps(flow_analysis['prompts'])}
- Queues: {queues_ctx}
- Lambdas: {lambdas_ctx}
- Hours of Operation: {hop_ctx}

## IMPORTANT RULES:
- Do NOT use OverrideSystemBehavior or FlowActionStarted
- EVERY test MUST end with TestControl EndTest in the LAST observation
- Only use event types: TestInitiated and MessageReceived

## TEST DEPTH - generate 3-7 observations to test the FULL path:

RULES:
1. First observation: TestInitiated (start the test)
2. Do NOT observe welcome/greeting. Start observing from the MENU PROMPT that asks for input
3. Send DTMF only on prompts containing "Press" or asking for input
4. If the flow asks for MORE input after first DTMF (like "enter your 4 digit number"), add another observation
5. Observe the RESPONSE/RESULT message after all inputs
6. Last observation: observe goodbye/final message with EndTest
7. Use SHORT keywords for text matching (2-4 words), not full sentences

SCENARIO TYPES the AI should generate:
- Happy path: Customer navigates menu successfully, gets expected response
- Multi-step: Customer makes multiple inputs (menu selection + PIN/number entry)
- Invalid input: Customer presses wrong key, gets error message
- Timeout: Customer doesnt press anything, gets timeout message
- Lex bot: Customer speaks to bot, bot responds with intent slots
- Queue transfer: Customer selects agent option, verify transfer happens
- After hours: Flow checks hours, customer gets closed message
- Lambda error: Lambda fails, customer hears error handling message
- Edge cases: boundary inputs, special characters, multiple retries

CRITICAL KEYWORD RULE: For the menu prompt, use a keyword UNIQUE to the menu that does NOT appear in the welcome message.
If menu says "Press 1 for account, Press 2 for service status", use "service status" or "check account" NOT "Press 1".

Example 1 - Simple menu (press 1):
- Obs 1: TestInitiated
- Obs 2: MessageReceived "service status" (unique menu keyword) -> DTMF "1"
- Obs 3: MessageReceived "company info" (response)
- Obs 4: MessageReceived "Thank you" -> EndTest

Example 2 - Multi-step with 4-digit input:
- Obs 1: TestInitiated
- Obs 2: MessageReceived "check account" (unique menu keyword) -> DTMF "1"
- Obs 3: MessageReceived "enter your" -> DTMF "1234"
- Obs 4: MessageReceived "account number" (result)
- Obs 5: MessageReceived "Goodbye" -> EndTest

Example 3 - Invalid input:
- Obs 1: TestInitiated
- Obs 2: MessageReceived "service status" (unique menu keyword) -> DTMF "9"
- Obs 3: MessageReceived "not valid" -> EndTest

Example 4 - Lex bot (use TextInput for chat/utterance):
- Obs 1: TestInitiated
- Obs 2: MessageReceived "how can I help" -> TextInput "I want to book a flight"
- Obs 3: MessageReceived "where are you flying from" -> TextInput "Seattle"
- Obs 4: MessageReceived "destination" -> TextInput "New York"
- Obs 5: MessageReceived "departure date" -> EndTest

Example 5 - Timeout (no input):
- Obs 1: TestInitiated
- Obs 2: MessageReceived "Press 1" (do NOT send any input - just observe)
- Obs 3: MessageReceived "try again" -> EndTest

Return ONLY a JSON array of observation objects. No wrapping object. No markdown."""

    obs_response = invoke_claude(SYSTEM_PROMPT, obs_prompt, max_tokens=3000)
    return _parse_observations(obs_response)


# ============================================================
# V2: Context-based generation (full flow JSON + resources)
# ============================================================

def generate_definitions_v2(flow_context: dict) -> list[dict]:
    """Generate test case definitions using full flow context."""
    log.info(f"V2: Generating definitions for '{flow_context['flow_name']}'")

    # Pre-build JSON strings to avoid f-string brace issues
    menus_json = json.dumps(flow_context['menus'], indent=2)
    messages_json = json.dumps(flow_context['messages'], indent=2)
    lambdas_json = json.dumps([{"name": l["name"], "runtime": l.get("runtime",""), "source_code": l.get("source_code","")[:500]} for l in flow_context['lambdas']], indent=2)
    hours_json = json.dumps(flow_context['hours_of_operation'], indent=2)
    queues_json = json.dumps(flow_context['queues'], indent=2)

    prompt = f"""You are an Amazon Connect testing expert. Analyze this contact flow and generate ALL test cases needed for full coverage.

## Flow: {flow_context['flow_name']}

## Flow Map (how the flow works):
{flow_context['flow_map']}

## Menu Prompts (DTMF input points):
{menus_json}

## Messages in the flow:
{messages_json}

## Lambda Functions:
{lambdas_json}

## Hours of Operation:
{hours_json}

## Queues:
{queues_json}

## Instructions:
Generate a test case for EVERY path through this flow:
- Each DTMF option (1, 2, 3, 4, etc.) — test what happens when pressed
- Invalid DTMF input — test pressing a key not in the options
- Timeout — test what happens when no input is given
- Lambda success path — what the Lambda returns and what message plays
- Lambda error path — what happens if Lambda fails
- Hours of operation — test open and closed paths
- Queue transfer — test agent transfer path
- Any multi-step paths (e.g., press 1 then enter PIN)

For each test case provide ONLY these fields (no observations):
- name: descriptive name
- description: what this test validates
- priority: P1 (happy path), P2 (error), P3 (edge case)
- type: happy_path, error, boundary, edge_case
- scenario: step-by-step using REAL message texts from the flow

DO NOT include observations or test steps. ONLY definitions.
Return ONLY a JSON array. No markdown code fences. No wrapping."""

    response = invoke_claude(SYSTEM_PROMPT, prompt, max_tokens=4000)
    defs = _parse_test_cases(response)
    log.info(f"V2: Generated {len(defs)} definitions")
    for d in defs:
        log.info(f"  [{d.get('priority','?')}] {d.get('name','?')}")
    return defs


def generate_observations_v2(flow_context: dict, definition: dict, channel: str = "VOICE_CALL") -> list[dict]:
    """Generate observations for a single test case using full flow context."""
    log.info(f"V2: Generating observations for '{definition.get('name', '?')}'")

    # Pre-build JSON strings
    flow_json = json.dumps(flow_context['flow_json'], indent=2)
    menus_json = json.dumps(flow_context['menus'], indent=2)
    messages_json = json.dumps(flow_context['messages'], indent=2)
    lambdas_json = json.dumps([{"name": l["name"], "source_code": l.get("source_code","")[:300]} for l in flow_context.get('lambdas', [])], indent=2)

    flow_map = flow_context.get('flow_map', '')

    prompt = f"""Generate test observations for this Amazon Connect test case.

## Test Case: {definition.get('name', '')}
## Scenario: {definition.get('scenario', definition.get('description', ''))}
## Channel: {channel}

## FLOW MAP (execution order):
{flow_map}

## COMPLETE FLOW JSON:
{flow_json}

## MESSAGES (exact texts the flow plays):
{messages_json}

## MENUS (DTMF input prompts):
{menus_json}

## LAMBDA FUNCTIONS:
{lambdas_json}

## HOW TO GENERATE OBSERVATIONS:

Read the flow JSON and follow the execution path for this test scenario.
Generate observations in the EXACT ORDER the flow executes them.

For each MessageParticipant in the path, create an observation with:
- Event Type: "MessageReceived"
- Text: use the EXACT text from the flow (or a unique 3-5 word excerpt)
- If this is a GetParticipantInput step, add a SendInstruction action with the DTMF key

FORMAT RULES:
- First observation: TestInitiated
- Last observation must have TestControl EndTest action
- Only event types: TestInitiated and MessageReceived (no FlowActionStarted, no OverrideSystemBehavior)
- MatchingCriteria: {{"Type": "Similarity"}} inside Properties
- DTMF Value must be a string like "1" not integer
- Transitions: chain observations via NextObservations, last one has empty Transitions {{}}

Return ONLY a JSON array. No markdown. No code fences."""

    response = invoke_claude(SYSTEM_PROMPT, prompt, max_tokens=3000)
    obs = _parse_observations(response)
    log.info(f"V2: Generated {len(obs)} observations for '{definition.get('name', '?')}'")
    return obs


def generate_full_coverage_tests(flow_name: str, flow_analysis: dict, channel: str = "CHAT") -> list[dict]:
    """AI auto-generate: Parse flow graph and generate test cases for ALL paths.

    Uses a 2-step approach:
    Step 1: Generate test case DEFINITIONS (names, descriptions, scenarios)
    Step 2: For each definition, generate the observations
    """
    # Step 1: Generate test case definitions (lightweight, no observations)
    step1_prompt = f"""Analyze this Amazon Connect contact flow and list ALL test cases needed for FULL COVERAGE.

## Flow: {flow_name}
## Channel: {channel}
## Decision points: {json.dumps(flow_analysis['decision_points'])}
## Lambdas: {json.dumps(flow_analysis['lambdas'])}
## Queues: {json.dumps(flow_analysis['queues'])}
## Prompts: {json.dumps(flow_analysis['prompts'])}
## Block types: {json.dumps(flow_analysis['block_types'])}
## Action details: {json.dumps(flow_analysis['actions_summary'][:15])}

Generate a JSON array of test case definitions. Each should have:
- name: descriptive test name
- description: what this test validates (include the specific path/scenario)
- priority: P1 (happy path), P2 (error), P3 (edge case)
- type: happy_path, error, boundary, or edge_case
- scenario: step-by-step description of what happens (e.g. "Customer calls, hears greeting, presses 1, gets transferred to billing queue")

Return ONLY a JSON array. No markdown. No observations field."""

    step1_response = invoke_claude(SYSTEM_PROMPT, step1_prompt, max_tokens=4000)
    definitions = _parse_test_cases(step1_response)

    # Build resource context once
    lambdas_ctx = json.dumps([{"name": l["name"], "arn": l["arn"]} for l in flow_analysis.get("lambdas", [])])
    queues_ctx = json.dumps([{"name": q["name"], "arn": q.get("arn", "")} for q in flow_analysis.get("queues", [])])
    hop_ctx = json.dumps(flow_analysis.get("hours_of_operation", []))

    # Step 2: For each definition, generate observations
    results = []
    for defn in definitions:
        obs_prompt = f"""Generate the observations array for this test case on flow "{flow_name}" (channel: {channel}).

## Test Case: {defn.get('name', '')}
## Scenario: {defn.get('scenario', defn.get('description', ''))}
## Flow context:
- Decision points: {json.dumps(flow_analysis['decision_points'])}
- Prompts: {json.dumps(flow_analysis['prompts'])}
- Queues: {queues_ctx}
- Lambdas: {lambdas_ctx}
- Hours of Operation: {hop_ctx}

## IMPORTANT:
- Use EXACT ARNs from above when generating OverrideSystemBehavior actions
- EVERY test MUST end with TestControl EndTest in the last observation
- If the test reaches a queue transfer, put EndTest in the SAME observation

Return ONLY a JSON array of observation objects. No wrapping object. No markdown."""

        obs_response = invoke_claude(SYSTEM_PROMPT, obs_prompt, max_tokens=3000)
        observations = _parse_observations(obs_response)

        results.append({
            "name": defn.get("name", "Unnamed Test"),
            "description": defn.get("description", ""),
            "priority": defn.get("priority", "P2"),
            "type": defn.get("type", "happy_path"),
            "channel": channel,
            "observations": observations,
        })

    return results


def generate_scenario_tests(flow_name: str, flow_analysis: dict, scenario: str, channel: str = "CHAT") -> list[dict]:
    """AI-assisted: Generate test cases for a specific scenario described by the user."""

    user_prompt = f"""Generate test cases for this specific scenario on an Amazon Connect contact flow.

## Scenario: {scenario}

## Flow: {flow_name}
## Channel: {channel}

## Flow Analysis:
- Total blocks: {flow_analysis['total_blocks']}
- Decision points: {json.dumps(flow_analysis['decision_points'], indent=2)}
- Lambda functions: {json.dumps(flow_analysis['lambdas'], indent=2)}
- Lex bots: {json.dumps(flow_analysis['lex_bots'], indent=2)}
- Queues: {json.dumps(flow_analysis['queues'], indent=2)}
- Prompts: {json.dumps(flow_analysis['prompts'], indent=2)}

## Action details:
{json.dumps(flow_analysis['actions_summary'][:30], indent=2)}

## Instructions:
1. Generate test cases that specifically cover the described scenario
2. Include the happy path for this scenario
3. Also include edge cases and error conditions related to this scenario
4. Each test case should be self-contained

Return a JSON array of test case definitions. Each should have:
- name: descriptive test name
- description: what this test validates
- priority: P1, P2, or P3
- type: happy_path, error, boundary, or edge_case
- scenario: step-by-step description of what happens

Return ONLY a JSON array. No markdown. No observations field."""

    step1_response = invoke_claude(SYSTEM_PROMPT, user_prompt, max_tokens=4000)
    definitions = _parse_test_cases(step1_response)

    # Generate observations for each definition
    results = []
    for defn in definitions:
        lambdas_ctx2 = json.dumps([{"name": l["name"], "arn": l["arn"]} for l in flow_analysis.get("lambdas", [])])
        queues_ctx2 = json.dumps([{"name": q["name"], "arn": q.get("arn", "")} for q in flow_analysis.get("queues", [])])
        hop_ctx2 = json.dumps(flow_analysis.get("hours_of_operation", []))
        obs_prompt = f"""Generate observations for: "{defn.get('name', '')}" on flow "{flow_name}" ({channel}).
Scenario: {defn.get('scenario', defn.get('description', ''))}
Decision points: {json.dumps(flow_analysis['decision_points'])}
Prompts: {json.dumps(flow_analysis['prompts'])}
Lambdas: {lambdas_ctx2}
Hours of Operation: {hop_ctx2}
Queues: {queues_ctx2}

IMPORTANT: Use EXACT ARNs. MUST end with TestControl EndTest in last observation.
Return ONLY a JSON array of observation objects. No markdown."""
        obs_response = invoke_claude(SYSTEM_PROMPT, obs_prompt, max_tokens=3000)
        observations = _parse_observations(obs_response)
        results.append({
            "name": defn.get("name", "Unnamed"),
            "description": defn.get("description", ""),
            "priority": defn.get("priority", "P2"),
            "type": defn.get("type", "happy_path"),
            "channel": channel,
            "observations": observations,
        })
    return results


def _parse_test_cases(response: str) -> list[dict]:
    """Parse LLM response into structured test cases."""
    # Strip markdown code fences if present
    text = response.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        # Remove first and last lines (code fences)
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)

    try:
        result = json.loads(text)
        if isinstance(result, list):
            return result
        elif isinstance(result, dict) and "test_cases" in result:
            return result["test_cases"]
        elif isinstance(result, dict):
            return [result]
    except json.JSONDecodeError:
        # Try to find JSON array in the response
        start = text.find("[")
        end = text.rfind("]") + 1
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end])
            except json.JSONDecodeError:
                pass

    return [{"error": "Failed to parse AI response", "raw": response[:500]}]


def _parse_observations(response: str) -> list[dict]:
    """Parse LLM response into an observations array."""
    text = response.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)

    try:
        result = json.loads(text)
        if isinstance(result, list):
            return result
        elif isinstance(result, dict) and "Observations" in result:
            return result["Observations"]
        elif isinstance(result, dict) and "observations" in result:
            return result["observations"]
    except json.JSONDecodeError:
        start = text.find("[")
        end = text.rfind("]") + 1
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end])
            except json.JSONDecodeError:
                pass
    return []
