"""Quick test: 4 simplified test cases against P3fusion ComplexFlow."""
import json, time, boto3

INSTANCE_ID = '36cffd7b-00ae-4767-820f-4bb5c3dd5674'
FLOW_ID = 'cc09111f-416b-424b-a116-3d3316b770d6'

client = boto3.client('connect', region_name='us-east-1')
from app.services.testcase_service import create_test_case

def make_obs(keyword, dtmf, response_keyword):
    return [
        {"Identifier": "I1", "Event": {"Identifier": "e1", "Type": "TestInitiated", "Actor": "System", "Properties": {}}, "Actions": [], "Transitions": {"NextObservations": ["I2"]}},
        {"Identifier": "I2", "Event": {"Identifier": "e2", "Type": "MessageReceived", "Actor": "System", "Properties": {"Text": keyword, "MatchingCriteria": {"Type": "Similarity"}}},
         "Actions": [{"Identifier": "a1", "Type": "SendInstruction", "Parameters": {"Actor": "Customer", "Instruction": {"Type": "DtmfInput", "Properties": {"Value": dtmf}}}, "Transitions": {}}],
         "Transitions": {"NextObservations": ["I3"]}},
        {"Identifier": "I3", "Event": {"Identifier": "e3", "Type": "MessageReceived", "Actor": "System", "Properties": {"Text": response_keyword, "MatchingCriteria": {"Type": "Similarity"}}},
         "Actions": [{"Identifier": "a2", "Type": "TestControl", "Parameters": {"ActionType": "TestControl", "Command": {"Type": "EndTest"}}, "Transitions": {}}],
         "Transitions": {}},
    ]

tests = [
    {"name": "DTMF 1 - Account Check",   "obs": make_obs("check your account", "1", "account number")},
    {"name": "DTMF 2 - Service Status",   "obs": make_obs("service status", "2", "operational")},
    {"name": "DTMF 3 - Agent Transfer",   "obs": make_obs("speak with agent", "3", "agent")},
    {"name": "DTMF 4 - Feedback",         "obs": make_obs("feedback", "4", "feedback")},
]

results = []
for t in tests:
    print(f"\n=== {t['name']} ===")
    result = create_test_case(
        instance_id=INSTANCE_ID, name=t["name"], flow_id=FLOW_ID,
        channel="VOICE_CALL", observations=t["obs"],
        description=t["name"], status="PUBLISHED",
    )
    if result.get("status") == "ERROR":
        print(f"  CREATE ERROR: {result.get('error', '')[:200]}")
        results.append({"name": t["name"], "result": "ERROR"})
        continue

    tc_id = result["test_case_id"]
    print(f"  Created: {tc_id}")

    exec_resp = client.start_test_case_execution(
        InstanceId=INSTANCE_ID, TestCaseId=tc_id,
        ClientToken=f"e-{int(time.time())}",
    )
    exec_id = exec_resp["TestCaseExecutionId"]
    print(f"  Executing: {exec_id}")

    final = "timeout"
    p = 0
    tot = 0
    for poll in range(24):
        time.sleep(5)
        raw = client.get_test_case_execution_summary(
            InstanceId=INSTANCE_ID, TestCaseId=tc_id, TestCaseExecutionId=exec_id,
        )
        status = raw.get("Status", "RUNNING")
        obs_sum = raw.get("ObservationSummary", {})
        p = obs_sum.get("ObservationsPassed", 0)
        f = obs_sum.get("ObservationsFailed", 0)
        tot = obs_sum.get("TotalObservations", 0)
        print(f"  Poll {poll+1}: {status} ({p}/{tot} passed, {f} failed)")
        if status in ("PASSED", "FAILED"):
            final = status
            break

    results.append({"name": t["name"], "result": final, "passed": p, "total": tot})
    try:
        client.delete_test_case(InstanceId=INSTANCE_ID, TestCaseId=tc_id)
        print(f"  Cleaned up")
    except:
        pass

print(f"\n========== FINAL RESULTS ==========")
for r in results:
    mark = "PASS" if r["result"] == "PASSED" else "FAIL"
    print(f"  [{mark}] {r['name']}: {r['result']} ({r.get('passed', '?')}/{r.get('total', '?')})")
