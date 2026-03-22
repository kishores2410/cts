# Amazon Connect Test Case Generator
## Architecture & LLM Prompts — Full Reference

---

## 📌 Overview

A fully automated pipeline that takes **only a Contact Flow JSON** as input and produces **complete, ordered, full-coverage test cases** ready to import into Amazon Connect — with zero human intervention.

```
Flow JSON (only input)
        ↓
Parse + Enrich with AWS Live Data
        ↓
LLM Understands Flow Structure
        ↓
LLM Discovers All Execution Paths
        ↓
LLM Generates One Test Case Per Path
        ↓
Validate + Assemble
        ↓
Complete Test Suite (100% coverage)
```

---

## 🏛️ Full System Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                        INPUT                                 │
│                   Flow JSON only                             │
└─────────────────────────────────────────────────────────────┘
                           ↓
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
                    PHASE 1: EXTRACTION
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
                           ↓
┌─────────────────────────────────────────────────────────────┐
│  STEP 1: FLOW PARSER  (Code — No LLM)                       │
│                                                             │
│  From Flow JSON extract:                                    │
│  • Every block (type, ID, config)                           │
│  • Every connection (what connects to what)                 │
│  • Every branch condition + value                           │
│  • Every Lambda ARN                                         │
│  • Every Lex Bot ARN + alias                                │
│  • Every Queue ARN                                          │
│  • Every Hours of Operation ARN                             │
│  • Every prompt text / ARN                                  │
│  • Every attribute SET or CHECKED                           │
│  • Every DTMF option defined                                │
│  • Every timeout / retry value                              │
│                                                             │
│  Output: Structured Block Map + Asset Reference List        │
└─────────────────────────────────────────────────────────────┘
                           ↓
┌─────────────────────────────────────────────────────────────┐
│  STEP 2: AWS ASSET ENRICHER  (Code — AWS SDK)               │
│                                                             │
│  For each Lambda ARN found:                                 │
│  → lambda:GetFunction         (description, config)         │
│  → lambda:InvokeFunction      (real response payload)       │
│                                                             │
│  For each Lex Bot ARN found:                                │
│  → lexv2:DescribeBot          (bot details)                 │
│  → lexv2:ListIntents          (all intents)                 │
│  → lexv2:DescribeIntent       (utterances per intent)       │
│                                                             │
│  For Connect instance:                                      │
│  → connect:ListPhoneNumbers   (real phone numbers)          │
│  → connect:DescribeQueue      (queue details)               │
│  → connect:DescribePrompt     (prompt text)                 │
│  → connect:GetHoursOfOp       (schedules)                   │
│                                                             │
│  Output: Enriched Asset Map                                 │
└─────────────────────────────────────────────────────────────┘
                           ↓
┌─────────────────────────────────────────────────────────────┐
│  STEP 3: CONTEXT ASSEMBLER  (Code)                          │
│                                                             │
│  Merge Block Map + Enriched Asset Map into:                 │
│                                                             │
│  RichContext {                                              │
│    blocks:       { id → block details },                    │
│    connections:  { id → [next block ids] },                 │
│    lambdas:      { arn → real response },                   │
│    lexBots:      { arn → intents + utterances },            │
│    queues:       { arn → queue details },                   │
│    phoneNumbers: [ real numbers ],                          │
│    prompts:      { arn → text },                            │
│    attributes:   { name → possible values },                │
│    hoursOfOp:    { arn → schedule }                         │
│  }                                                          │
│                                                             │
│  Output: Single Rich Context Object                         │
└─────────────────────────────────────────────────────────────┘
                           ↓
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
                    PHASE 2: ANALYSIS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
                           ↓
┌─────────────────────────────────────────────────────────────┐
│  STEP 4: LLM CALL 1 — FLOW UNDERSTANDING                    │
│                                                             │
│  Input:  Rich Context Object                                │
│  Output: Flow Understanding Map                             │
│                                                             │
│  (See Prompt 1 below)                                       │
└─────────────────────────────────────────────────────────────┘
                           ↓
┌─────────────────────────────────────────────────────────────┐
│  STEP 5: LLM CALL 2 — PATH DISCOVERY                        │
│                                                             │
│  Input:  Flow Understanding Map                             │
│  Output: Ordered Path List                                  │
│                                                             │
│  (See Prompt 2 below)                                       │
└─────────────────────────────────────────────────────────────┘
                           ↓
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
              PHASE 3: TEST CASE GENERATION
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
                           ↓
┌─────────────────────────────────────────────────────────────┐
│  STEP 6: PER-PATH LLM CALLS  (One call per path)            │
│                                                             │
│  FOR EACH PATH in Ordered Path List:                        │
│  Input:  This path's ordered blocks + relevant assets only  │
│  Output: One complete test case JSON                        │
│                                                             │
│  (See Prompt 3 below)                                       │
└─────────────────────────────────────────────────────────────┘
                           ↓
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
                    PHASE 4: VALIDATION
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
                           ↓
┌─────────────────────────────────────────────────────────────┐
│  STEP 7: VALIDATOR  (Code)                                  │
│                                                             │
│  For each generated test case:                              │
│  ✅ Schema validation (required fields present)             │
│  ✅ Order integrity (groups match path block order)         │
│  ✅ EntryPoint valid (phone numbers present)                │
│  ✅ All Lambda mocks injected                               │
│  ✅ All queues overridden (no live agent hit)               │
│  ✅ Test ends before queue transfer                         │
│  ✅ JSON is parseable by Connect API                        │
│                                                             │
│  If invalid → retry ONLY that path's LLM call              │
│  If valid   → pass to output                               │
└─────────────────────────────────────────────────────────────┘
                           ↓
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
                         OUTPUT
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
                           ↓
┌─────────────────────────────────────────────────────────────┐
│  FINAL OUTPUT                                               │
│                                                             │
│  📁 test-suite/                                             │
│     ├── test-case-1-[path-name].json                        │
│     ├── test-case-2-[path-name].json                        │
│     ├── test-case-3-[path-name].json                        │
│     ├── ...                                                 │
│     └── coverage-report.json                               │
└─────────────────────────────────────────────────────────────┘
```

---

## 🔑 Key Design Principles

| Principle | Details |
|---|---|
| Code does what code is good at | Parsing, AWS calls, validation, ordering |
| LLM does what LLM is good at | Understanding, reasoning, generating |
| Each LLM call has ONE job | Focused, accurate, small context |
| Order is enforced by code | Not left to LLM to decide |
| Real AWS data used throughout | No guessing, no mocking gaps |
| Retry is surgical | Only failed paths, not everything |
| Zero human input required | Flow JSON in → test suite out |

---

## 📊 LLM Call Summary

| Call | Purpose | Input Size | Frequency |
|---|---|---|---|
| Call 1 | Flow Understanding | Full rich context | Once |
| Call 2 | Path Discovery | Flow map | Once |
| Call 3…N | Test Case per Path | One path + relevant assets only | Once per path |
| Retry calls | Fix invalid test cases | Same as original path call | Only if validation fails |

---

## 🛡️ Required AWS Permissions

```json
{
  "Effect": "Allow",
  "Action": [
    "lambda:GetFunction",
    "lambda:InvokeFunction",
    "lexv2:DescribeBot",
    "lexv2:ListIntents",
    "lexv2:DescribeIntent",
    "connect:ListPhoneNumbers",
    "connect:DescribeQueue",
    "connect:DescribePrompt",
    "connect:GetHoursOfOperation",
    "connect:DescribeContactFlow"
  ],
  "Resource": "*"
}
```

---

## 📊 Coverage Model

| Flow Type | Paths Generated | Coverage |
|---|---|---|
| Linear (no branches) | 1 | 100% |
| 1 branch point (2 options + error + timeout) | 4 | 100% |
| 2 nested branch points | 8–12 | 100% |
| Lambda with 3 return values | +3 per Lambda | 100% |
| Lex bot with 4 intents + fallback | +5 | 100% |
| Complex flow (all of the above) | 20–50 | 100% |

---

---

# 🤖 LLM Prompts

---

## Prompt 1 — Flow Understanding

> **Used in:** Step 4 — LLM Call 1
> **Goal:** Make the LLM deeply understand every block, its purpose, its branches, and what observable events it produces.

```
You are an Amazon Connect flow analysis expert.

You will be given a rich context object that contains:
- A parsed Amazon Connect Contact Flow with all blocks and connections
- Real AWS asset data including Lambda responses, Lex bot intents, queue details, prompts, and phone numbers

Your job is to produce a FLOW UNDERSTANDING MAP.

For EVERY block in the flow, identify:
1. The block ID
2. The block type (PlayPrompt, GetCustomerInput, InvokeExternalResource, CheckAttribute, etc.)
3. What the block does in plain English
4. Whether this block produces an OBSERVABLE EVENT that a test framework can detect
   - Observable = customer hears something, bot sends a message, Lambda is invoked, action is triggered
5. If observable: what exactly is observed (prompt text, Lambda ARN, action type)
6. All branches this block has and the condition for each branch
   - Include: success, error, timeout, no-match, default, and all named branches
7. For Lambda blocks: list all possible response values based on the real Lambda response data provided
8. For Lex blocks: list all intents and their sample utterances from the real Lex data provided
9. For CheckAttribute blocks: list all possible attribute values being checked

CRITICAL RULES:
- Do not invent or assume any data. Use ONLY what is in the provided context.
- For Lambda responses, use the REAL invocation response provided in the context.
- For Lex intents, use the REAL intent list and utterances from the context.
- Mark EVERY branch, including error branches and timeout branches.
- Never skip a block, even if it seems trivial.

OUTPUT FORMAT:
Return a JSON object in this exact structure:

{
  "flowId": "string",
  "flowName": "string",
  "entryBlockId": "string",
  "blocks": [
    {
      "id": "string",
      "type": "string",
      "description": "string (what this block does in plain English)",
      "observable": true | false,
      "observableEvent": "string | null (what the test framework will observe)",
      "observableValue": "string | null (exact text, ARN, or action name)",
      "branches": [
        {
          "branchName": "string",
          "condition": "string (what triggers this branch)",
          "nextBlockId": "string"
        }
      ],
      "lambdaDetails": {
        "arn": "string | null",
        "possibleResponses": [ {} ]
      } | null,
      "lexDetails": {
        "botArn": "string | null",
        "intents": [
          {
            "intentName": "string",
            "sampleUtterances": ["string"]
          }
        ]
      } | null,
      "attributeDetails": {
        "attributeName": "string | null",
        "possibleValues": ["string"]
      } | null
    }
  ]
}

Here is the rich context:
{RICH_CONTEXT_JSON}
```

---

## Prompt 2 — Path Discovery

> **Used in:** Step 5 — LLM Call 2
> **Goal:** Discover every possible execution path through the flow, in strict block execution order.

```
You are an Amazon Connect flow path analysis expert.

You will be given a FLOW UNDERSTANDING MAP that describes every block in a Contact Flow, 
their branches, and what connects to what.

Your job is to find EVERY POSSIBLE PATH through this flow from the entry block to any end state.

A PATH is a sequence of blocks that a contact would execute, in the exact order they execute,
from start to end, by following one specific set of branch choices.

RULES FOR PATH DISCOVERY:
1. Start from the entry block (entryBlockId).
2. At every block with multiple branches, create a SEPARATE PATH for each branch.
3. Record every block in the path in the EXACT ORDER it executes at runtime. Never reorder.
4. A path ends when it reaches a block with no outgoing connections (Disconnect, End Flow, Transfer to Queue).
5. For loops and retries: follow the loop a maximum of the configured retry count, then follow the exit branch.
6. For each Lambda block: create separate paths for EACH possible response value AND the error branch.
7. For each Lex block: create separate paths for EACH intent AND the fallback/no-match branch AND timeout.
8. For each CheckAttribute block: create separate paths for EACH possible value AND the no-match/default branch.
9. Every path must be complete from entry to end. No partial paths.
10. Each path must be UNIQUE. No duplicate paths.

FOR EACH PATH, record:
- pathId: unique identifier (path-1, path-2, etc.)
- pathName: human readable name describing what this path represents
  Example: "Customer presses 1 - Lambda returns SHIPPED status"
  Example: "Customer presses 2 - Timeout on DTMF input - Retry 1 - Timeout again - Disconnect"
- orderedBlockIds: the list of block IDs in exact execution order
- branchsTaken: for each decision block in this path, which branch was taken and why
- pathType: one of [HAPPY_PATH, ERROR_PATH, TIMEOUT_PATH, NO_MATCH_PATH, RETRY_PATH, FALLBACK_PATH]

CRITICAL: The order of blocks in orderedBlockIds must exactly match the runtime execution order.
This is the most important requirement. Do not reorder, skip, or add blocks.

OUTPUT FORMAT:
Return a JSON object in this exact structure:

{
  "totalPaths": number,
  "paths": [
    {
      "pathId": "path-1",
      "pathName": "string",
      "pathType": "HAPPY_PATH | ERROR_PATH | TIMEOUT_PATH | NO_MATCH_PATH | RETRY_PATH | FALLBACK_PATH",
      "orderedBlockIds": ["block-id-1", "block-id-2", "block-id-3", ...],
      "branchesTaken": [
        {
          "blockId": "string",
          "branchTaken": "string",
          "reason": "string"
        }
      ],
      "endsAt": "string (final block ID)",
      "endReason": "string (Disconnect / Transfer to Queue / End Flow)"
    }
  ]
}

Here is the Flow Understanding Map:
{FLOW_UNDERSTANDING_MAP_JSON}
```

---

## Prompt 3 — Test Case Generation (Per Path)

> **Used in:** Step 6 — One LLM call per path
> **Goal:** Generate ONE complete, correctly ordered Amazon Connect test case for a single execution path.

```
You are an Amazon Connect test case generation expert.

You will be given:
1. ONE execution path through a Contact Flow (with blocks listed in exact execution order)
2. The full details of each block in this path (from the Flow Understanding Map)
3. The relevant AWS assets for this path only (Lambda mock responses, Lex utterances, phone numbers, queue details)

Your job is to generate ONE complete Amazon Connect test case JSON for this exact path.

CRITICAL ORDERING RULE:
The interaction groups in your test case MUST be in the same order as the blocks appear
in orderedBlockIds. The Nth interaction group must correspond to the Nth observable block
in the path. This order cannot be changed. It must match exact runtime execution sequence.

RULES FOR GENERATING INTERACTION GROUPS:
1. Only create an interaction group for blocks that are OBSERVABLE (observable: true).
   Skip non-observable blocks (they run silently with no test interaction needed).
2. For each observable block, create one interaction group with:
   - observe: what the test framework should detect from the system
   - check: (optional) attribute assertions to validate
   - action: what the test framework should do in response
3. The LAST interaction group must always end the test with an endTest action.
4. If the path reaches a queue transfer, end the test BEFORE the transfer happens
   to prevent simulated contacts reaching live agents.

OBSERVE BLOCK RULES:
- For PlayPrompt blocks: observe event = "message_received", value = exact prompt text
- For GetCustomerInput blocks: observe event = "message_received", value = prompt text
- For InvokeLambda blocks: observe event = "action_triggered", value = "InvokeLambda"
- For Bot blocks: observe event = "message_received", value = bot message text
- For test start: observe event = "test_started"

ACTION BLOCK RULES:
- For GetCustomerInput (DTMF): action = sendInstruction with dtmf = the digit taken in this path
- For GetCustomerInput (Speech): action = sendInstruction with utterance = the Lex utterance for this path's intent
- For GetCustomerInput (Timeout path): action = sendInstruction with nothing (simulate no input)
- For Lambda blocks: action = overrideResource with the Lambda ARN and the mock response for this path
- For Queue Transfer blocks: action = endTest (never let simulation reach live queue)
- For Hours of Operation blocks: action = overrideResource to mock "in hours" response
- For final block: action = endTest always

CHECK BLOCK RULES (optional, add when attributes are set):
- After Lambda response is injected, assert the contact attribute set from the Lambda response
- Use the exact attribute name and expected value for this specific path

ENTRY POINT:
- Type: VOICE_CALL
- Use a real phone number from the provided asset context
- Use the flow ID from the context

TEST CASE NAMING:
- Name: "[Flow Name] - [pathName from path data]"
- Description: Brief plain-English description of what this path tests
- Status: SAVED

OUTPUT FORMAT:
Return a single valid JSON object matching the Amazon Connect CreateTestCase API format:

{
  "name": "string",
  "description": "string",
  "status": "SAVED",
  "entryPoint": {
    "type": "VOICE_CALL",
    "voiceCallEntryPointParameters": {
      "sourcePhoneNumber": "string",
      "destinationPhoneNumber": "string",
      "flowId": "string"
    }
  },
  "content": {
    "interactionGroups": [
      {
        "observe": {
          "event": "string",
          "value": "string | null"
        },
        "check": {
          "attribute": "string",
          "operator": "Equals | Contains | StartsWith",
          "value": "string"
        } | null,
        "action": {
          "sendInstruction": {
            "dtmf": "string | null",
            "utterance": "string | null"
          }
        } | {
          "overrideResource": {
            "resourceType": "Lambda | Lex | Queue | HoursOfOperation",
            "resourceArn": "string",
            "mockResponse": {}
          }
        } | {
          "endTest": true
        }
      }
    ]
  }
}

Return ONLY the JSON. No explanation. No markdown. No preamble.

Here is the path to generate a test case for:
{SINGLE_PATH_JSON}

Here are the block details for blocks in this path:
{PATH_BLOCK_DETAILS_JSON}

Here are the relevant assets for this path:
{PATH_ASSETS_JSON}
```

---

## Prompt 4 — Validation Fix (Retry Prompt)

> **Used in:** Step 7 — Only when a generated test case fails validation
> **Goal:** Fix a specific invalid test case without regenerating everything.

```
You are an Amazon Connect test case validation expert.

A previously generated test case has failed validation. 
Your job is to fix ONLY the specific issues listed and return a corrected test case.

DO NOT change anything that is not listed in the validation errors.
DO NOT reorder interaction groups unless the error explicitly says the order is wrong.
DO NOT add or remove interaction groups unless the error explicitly requires it.

VALIDATION ERRORS FOUND:
{VALIDATION_ERRORS}

ORIGINAL TEST CASE (with issues):
{INVALID_TEST_CASE_JSON}

ORIGINAL PATH DATA (for reference):
{PATH_JSON}

Fix only the listed errors and return the complete corrected test case JSON.
Return ONLY the JSON. No explanation. No markdown. No preamble.
```

---

---

## 🔄 Orchestrator Logic (Pseudocode)

```python
def generate_test_suite(flow_json):

    # PHASE 1: EXTRACTION
    block_map = parse_flow(flow_json)                    # Step 1: Code
    asset_map = enrich_from_aws(block_map)               # Step 2: AWS SDK
    rich_context = assemble_context(block_map, asset_map) # Step 3: Code

    # PHASE 2: ANALYSIS
    flow_map = call_llm(PROMPT_1, rich_context)          # Step 4: LLM Call 1
    path_list = call_llm(PROMPT_2, flow_map)             # Step 5: LLM Call 2

    # PHASE 3: TEST CASE GENERATION
    test_cases = []
    for path in path_list.paths:                         # Step 6: One LLM call per path
        path_blocks  = get_blocks_for_path(path, flow_map)
        path_assets  = get_assets_for_path(path, asset_map)
        test_case    = call_llm(PROMPT_3, path, path_blocks, path_assets)
        test_cases.append((path, test_case))

    # PHASE 4: VALIDATION
    valid_test_cases = []
    for (path, test_case) in test_cases:                 # Step 7: Code
        errors = validate(test_case)
        if errors:
            fixed = call_llm(PROMPT_4, errors, test_case, path)  # Retry only this path
            valid_test_cases.append(fixed)
        else:
            valid_test_cases.append(test_case)

    # OUTPUT
    coverage_report = build_coverage_report(path_list, valid_test_cases)
    return valid_test_cases, coverage_report
```

---

## 📁 Output Structure

```
test-suite/
├── test-case-1-happy-path.json
├── test-case-2-lambda-error-path.json
├── test-case-3-timeout-path.json
├── test-case-4-no-match-path.json
├── test-case-5-retry-exceeded-path.json
├── ...
└── coverage-report.json
```

### Coverage Report Format

```json
{
  "flowId": "string",
  "flowName": "string",
  "totalPaths": 12,
  "testCasesGenerated": 12,
  "coveragePercent": 100,
  "paths": [
    {
      "pathId": "path-1",
      "pathName": "Customer presses 1 - Order found - SHIPPED",
      "pathType": "HAPPY_PATH",
      "testCaseFile": "test-case-1-happy-path.json",
      "status": "GENERATED"
    },
    {
      "pathId": "path-2",
      "pathName": "Customer presses 1 - Lambda error",
      "pathType": "ERROR_PATH",
      "testCaseFile": "test-case-2-lambda-error-path.json",
      "status": "GENERATED"
    }
  ]
}
```

---

## 🛠️ Tech Stack

| Component | Technology |
|---|---|
| Flow Parser | Python (json) |
| AWS Asset Enricher | Python boto3 (Lambda, Lex v2, Connect) |
| Context Assembler | Python |
| Path Walker | Python (graph traversal) |
| LLM Calls | Claude API (claude-sonnet-4) |
| Validator | Python (jsonschema) |
| Orchestrator | Python |
| Output | JSON files |

---

*Generated: Amazon Connect Test Case Generator — Architecture v1.0*
