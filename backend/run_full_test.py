"""Full pipeline test: generate + execute ALL test cases against P3fusion ComplexFlow."""
import json, time, boto3

INSTANCE_ID = '36cffd7b-00ae-4767-820f-4bb5c3dd5674'
FLOW_ID = 'cc09111f-416b-424b-a116-3d3316b770d6'

print("=== GENERATING FULL TEST SUITE ===")
from app.services.test_generator import generate_full_test_suite
start = time.time()
result = generate_full_test_suite(INSTANCE_ID, FLOW_ID, "VOICE_CALL")
elapsed = time.time() - start

print(f"\nGeneration took {elapsed:.1f}s")
print(f"Flow: {result['flow_name']}")
print(f"Paths: {result['total_paths']}, Test cases: {result['total_test_cases']}")

# Show all test cases
for i, tc in enumerate(result["test_cases"]):
    obs = tc.get("observations", [])
    has_override = any(
        a.get("Type") == "OverrideSystemBehavior"
        for o in obs for a in o.get("Actions", [])
    )
    override_str = " [MOCK]" if has_override else ""
    print(f"\n  [{i+1}] {tc.get('name', '?')} ({len(obs)} obs){override_str}")
    for j, o in enumerate(obs):
        event = o.get("Event", {}).get("Type", "?")
        text = (o.get("Event", {}).get("Properties", {}) or {}).get("Text", "")[:50]
        actions = []
        for a in o.get("Actions", []):
            t = a.get("Type", "?")
            if t == "SendInstruction":
                v = a.get("Parameters", {}).get("Instruction", {}).get("Properties", {}).get("Value", "")
                actions.append(f"DTMF={v}")
            elif t == "TestControl":
                actions.append("EndTest")
            elif t == "OverrideSystemBehavior":
                actions.append("MOCK")
        print(f"      Obs {j+1}: {event} | \"{text}\" | {actions}")

# Save
with open("generated_test_cases_v3.json", "w") as f:
    json.dump(result, f, indent=2, default=str)

# Execute ALL test cases
print(f"\n\n=== EXECUTING ALL {len(result['test_cases'])} TEST CASES ===")
client = boto3.client("connect", region_name="us-east-1")
from app.services.testcase_service import create_test_case

results_list = []
for i, tc in enumerate(result["test_cases"]):
    name = tc["name"]
    obs = tc["observations"]
    print(f"\n--- [{i+1}/{len(result['test_cases'])}] {name} ({len(obs)} obs) ---")

    res = create_test_case(
        instance_id=INSTANCE_ID, name=name, flow_id=FLOW_ID,
        channel="VOICE_CALL", observations=obs,
        description=tc.get("description", ""), status="PUBLISHED",
    )
    if res.get("status") == "ERROR":
        print(f"  CREATE ERROR: {res.get('error', '')[:200]}")
        results_list.append({"name": name, "result": "CREATE_ERROR", "passed": 0, "total": 0})
        continue

    tc_id = res["test_case_id"]

    try:
        exec_resp = client.start_test_case_execution(
            InstanceId=INSTANCE_ID, TestCaseId=tc_id,
            ClientToken=f"e-{int(time.time())}-{i}",
        )
        exec_id = exec_resp["TestCaseExecutionId"]

        final = "timeout"
        p = 0
        tot = 0
        for poll in range(24):  # 2 min max
            time.sleep(5)
            raw = client.get_test_case_execution_summary(
                InstanceId=INSTANCE_ID, TestCaseId=tc_id, TestCaseExecutionId=exec_id,
            )
            status = raw.get("Status", "RUNNING")
            obs_sum = raw.get("ObservationSummary", {})
            p = obs_sum.get("ObservationsPassed", 0)
            f_count = obs_sum.get("ObservationsFailed", 0)
            tot = obs_sum.get("TotalObservations", 0)
            if poll % 3 == 0 or status in ("PASSED", "FAILED"):
                print(f"  Poll {poll+1}: {status} ({p}/{tot} passed, {f_count} failed)")
            if status in ("PASSED", "FAILED"):
                final = status
                break

        results_list.append({"name": name, "result": final, "passed": p, "total": tot})

    except Exception as e:
        print(f"  EXEC ERROR: {str(e)[:200]}")
        results_list.append({"name": name, "result": "EXEC_ERROR", "passed": 0, "total": 0})

    # Cleanup
    try:
        client.delete_test_case(InstanceId=INSTANCE_ID, TestCaseId=tc_id)
    except:
        pass

# Final report
print(f"\n\n{'='*60}")
print(f"  FINAL RESULTS: P3fusion_SupportCenter_ComplexFlow")
print(f"{'='*60}")
passed_count = sum(1 for r in results_list if r["result"] == "PASSED")
failed_count = sum(1 for r in results_list if r["result"] != "PASSED")
print(f"  PASSED: {passed_count}/{len(results_list)}")
print(f"  FAILED: {failed_count}/{len(results_list)}")
print()
for r in results_list:
    mark = "PASS" if r["result"] == "PASSED" else "FAIL"
    print(f"  [{mark}] {r['name']}: {r['result']} ({r.get('passed', '?')}/{r.get('total', '?')})")

print(f"\n  Pass rate: {passed_count}/{len(results_list)} ({100*passed_count//max(len(results_list),1)}%)")
