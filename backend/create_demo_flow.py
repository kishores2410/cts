"""Create a demo flow in Connect for testing the Test Studio."""
import json, boto3

client = boto3.client('connect', region_name='us-east-1')
INSTANCE_ID = '36cffd7b-00ae-4767-820f-4bb5c3dd5674'
HOP_ARN = f"arn:aws:connect:us-east-1:039289871235:instance/{INSTANCE_ID}/operating-hours/33671db2-12b2-416a-8bbf-1d7994413c80"
QUEUE_ARN = f"arn:aws:connect:us-east-1:039289871235:instance/{INSTANCE_ID}/queue/04292209-76fb-4141-897a-87b397472183"
FLOW_ID = "cc09111f-416b-424b-a116-3d3316b770d6"

flow = {
    "Version": "2019-10-30",
    "StartAction": "check-hours",
    "Metadata": {"entryPointPosition": {"x": 20, "y": 20}, "ActionMetadata": {}},
    "Actions": [
        {
            "Identifier": "check-hours",
            "Type": "CheckHoursOfOperation",
            "Parameters": {"HoursOfOperationId": HOP_ARN},
            "Transitions": {
                "NextAction": "closed-msg",
                "Conditions": [
                    {"NextAction": "welcome-msg", "Condition": {"Operator": "Equals", "Operands": ["True"]}},
                    {"NextAction": "closed-msg", "Condition": {"Operator": "Equals", "Operands": ["False"]}}
                ],
                "Errors": [{"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]
            }
        },
        {
            "Identifier": "welcome-msg",
            "Type": "MessageParticipant",
            "Parameters": {"Text": "Welcome to P3fusion Test Center. This is a demo flow for testing."},
            "Transitions": {"NextAction": "main-menu", "Errors": [{"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}
        },
        {
            "Identifier": "main-menu",
            "Type": "GetParticipantInput",
            "Parameters": {
                "StoreInput": "False",
                "InputTimeLimitSeconds": "10",
                "Text": "Press 1 for company information. Press 2 to check service status. Press 3 to speak with an agent."
            },
            "Transitions": {
                "NextAction": "invalid-msg",
                "Conditions": [
                    {"NextAction": "info-msg", "Condition": {"Operator": "Equals", "Operands": ["1"]}},
                    {"NextAction": "status-msg", "Condition": {"Operator": "Equals", "Operands": ["2"]}},
                    {"NextAction": "transfer-msg", "Condition": {"Operator": "Equals", "Operands": ["3"]}}
                ],
                "Errors": [
                    {"NextAction": "invalid-msg", "ErrorType": "InputTimeLimitExceeded"},
                    {"NextAction": "invalid-msg", "ErrorType": "NoMatchingCondition"},
                    {"NextAction": "error-msg", "ErrorType": "NoMatchingError"}
                ]
            }
        },
        {
            "Identifier": "info-msg",
            "Type": "MessageParticipant",
            "Parameters": {"Text": "P3fusion is a cloud consulting company specializing in Amazon Connect. We have helped over 100 clients worldwide."},
            "Transitions": {"NextAction": "goodbye-msg", "Errors": [{"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}
        },
        {
            "Identifier": "status-msg",
            "Type": "MessageParticipant",
            "Parameters": {"Text": "All systems are currently operational. Service uptime is 99.9 percent. No issues at this time."},
            "Transitions": {"NextAction": "goodbye-msg", "Errors": [{"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}
        },
        {
            "Identifier": "transfer-msg",
            "Type": "MessageParticipant",
            "Parameters": {"Text": "Please hold while we connect you to an agent. Thank you for your patience."},
            "Transitions": {"NextAction": "disconnect", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}
        },
        {
            "Identifier": "invalid-msg",
            "Type": "MessageParticipant",
            "Parameters": {"Text": "Sorry, that is not a valid option. Goodbye."},
            "Transitions": {"NextAction": "disconnect", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}
        },
        {
            "Identifier": "closed-msg",
            "Type": "MessageParticipant",
            "Parameters": {"Text": "We are currently closed. Please call back during business hours. Goodbye."},
            "Transitions": {"NextAction": "disconnect", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}
        },
        {
            "Identifier": "goodbye-msg",
            "Type": "MessageParticipant",
            "Parameters": {"Text": "Thank you for calling P3fusion Test Center. Goodbye."},
            "Transitions": {"NextAction": "disconnect", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}
        },
        {
            "Identifier": "error-msg",
            "Type": "MessageParticipant",
            "Parameters": {"Text": "We are experiencing a technical issue. Please try again later."},
            "Transitions": {"NextAction": "disconnect", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}
        },
        {
            "Identifier": "disconnect",
            "Type": "DisconnectParticipant",
            "Parameters": {},
            "Transitions": {}
        }
    ]
}

client.update_contact_flow_content(InstanceId=INSTANCE_ID, ContactFlowId=FLOW_ID, Content=json.dumps(flow))
client.update_contact_flow_metadata(InstanceId=INSTANCE_ID, ContactFlowId=FLOW_ID,
    Name="P3fusion_TestStudio_DemoFlow",
    Description="Demo flow for Test Studio - always open, DTMF menu with 3 options")

print("Flow updated!")
print(f"  ID: {FLOW_ID}")
print(f"  Instance: p3f-test")
print()
print("Structure:")
print("  Check Hours (24/7) -> Welcome")
print("  -> Menu: Press 1=Info, 2=Status, 3=Agent")
print("    1 -> 'P3fusion is a cloud consulting company...' -> Goodbye")
print("    2 -> 'All systems operational, 99.9%' -> Goodbye")
print("    3 -> 'Please hold, connecting to agent' -> Disconnect")
print("    Invalid/Timeout -> 'Not valid option' -> Disconnect")
print("  Closed -> 'We are closed' -> Disconnect")
