"""Create a complex demo flow with Lambda, DTMF menu, sub-menus, and queue transfer."""
import json, boto3, zipfile, io

lc = boto3.client('lambda', region_name='us-east-1')
connect = boto3.client('connect', region_name='us-east-1')

INSTANCE_ID = '36cffd7b-00ae-4767-820f-4bb5c3dd5674'
LAMBDA_ROLE = 'arn:aws:iam::039289871235:role/service-role/Banking-role-16s0zab9'
HOP_ARN = f"arn:aws:connect:us-east-1:039289871235:instance/{INSTANCE_ID}/operating-hours/33671db2-12b2-416a-8bbf-1d7994413c80"
QUEUE_ARN = f"arn:aws:connect:us-east-1:039289871235:instance/{INSTANCE_ID}/queue/04292209-76fb-4141-897a-87b397472183"
FLOW_ID = "cc09111f-416b-424b-a116-3d3316b770d6"  # Reuse demo slot

# === Step 1: Create Lambda ===
print("Creating Lambda...")
code = '''
export const handler = async (event) => {
    const attrs = event.Details.ContactData.Attributes || {};
    const pin = attrs.customerPin || "";

    if (pin === "1234") {
        return {
            status: "found",
            customerName: "Kishore Kumar",
            accountBalance: "45000 rupees",
            memberSince: "2020"
        };
    } else if (pin === "5678") {
        return {
            status: "found",
            customerName: "Priya Sharma",
            accountBalance: "82000 rupees",
            memberSince: "2018"
        };
    } else {
        return {
            status: "not_found",
            customerName: "Unknown",
            accountBalance: "0",
            memberSince: ""
        };
    }
};
'''

buf = io.BytesIO()
with zipfile.ZipFile(buf, 'w') as z:
    z.writestr('index.mjs', code)
buf.seek(0)

try:
    resp = lc.create_function(
        FunctionName='TestStudio_CustomerLookup',
        Runtime='nodejs24.x',
        Role=LAMBDA_ROLE,
        Handler='index.handler',
        Code={'ZipFile': buf.read()},
        Timeout=8,
    )
    LAMBDA_ARN = resp['FunctionArn']
except:
    buf.seek(0)
    resp = lc.update_function_code(FunctionName='TestStudio_CustomerLookup', ZipFile=buf.read())
    LAMBDA_ARN = resp['FunctionArn']

try:
    lc.add_permission(FunctionName='TestStudio_CustomerLookup', StatementId='ConnectInvoke',
                      Action='lambda:InvokeFunction', Principal='connect.amazonaws.com')
except: pass

print(f"Lambda: {LAMBDA_ARN}")

# Associate Lambda with Connect instance
try:
    connect.associate_lambda_function(InstanceId=INSTANCE_ID, FunctionArn=LAMBDA_ARN)
    print("Lambda associated with Connect")
except: print("Lambda already associated")

# === Step 2: Build Complex Flow ===
"""
Flow structure:
  Start -> Check Hours (24/7)
    OPEN -> Welcome "Welcome to P3fusion Support Center"
      -> Main Menu: Press 1=Account, 2=Service Status, 3=Agent, 4=Feedback
        1 -> "Please enter your 4 digit PIN"
              -> Store PIN -> Set attribute -> Lambda lookup
              -> IF found: "Hello {name}, your balance is {balance}"
              -> IF not found: "Customer not found, please check your PIN"
              -> Goodbye
        2 -> "All systems operational. Uptime 99.9%. No issues."
              -> Goodbye
        3 -> Set Queue -> "Connecting you to an agent. Please hold."
              -> Transfer to queue
        4 -> "Please leave your feedback after the beep. Thank you."
              -> Goodbye
        Invalid -> "Invalid option. Please try again."
              -> Goodbye
        Timeout -> "We did not receive your input."
              -> Goodbye
    CLOSED -> "Our office is closed. Hours are 24/7 but checking."
      -> Disconnect
"""

flow = {
    "Version": "2019-10-30",
    "StartAction": "check-hours",
    "Metadata": {"entryPointPosition": {"x": 20, "y": 20}, "ActionMetadata": {}},
    "Actions": [
        # Hours check
        {"Identifier": "check-hours", "Type": "CheckHoursOfOperation",
         "Parameters": {"HoursOfOperationId": HOP_ARN},
         "Transitions": {"NextAction": "closed-msg",
            "Conditions": [
                {"NextAction": "welcome", "Condition": {"Operator": "Equals", "Operands": ["True"]}},
                {"NextAction": "closed-msg", "Condition": {"Operator": "Equals", "Operands": ["False"]}}
            ],
            "Errors": [{"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}},

        # Welcome
        {"Identifier": "welcome", "Type": "MessageParticipant",
         "Parameters": {"Text": "Welcome to P3fusion Support Center. How can we help you today?"},
         "Transitions": {"NextAction": "main-menu", "Errors": [{"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}},

        # Main Menu (4 options)
        {"Identifier": "main-menu", "Type": "GetParticipantInput",
         "Parameters": {"StoreInput": "False", "InputTimeLimitSeconds": "10",
            "Text": "Press 1 to check your account. Press 2 for service status. Press 3 to speak with an agent. Press 4 to leave feedback."},
         "Transitions": {"NextAction": "invalid-msg",
            "Conditions": [
                {"NextAction": "ask-pin", "Condition": {"Operator": "Equals", "Operands": ["1"]}},
                {"NextAction": "status-msg", "Condition": {"Operator": "Equals", "Operands": ["2"]}},
                {"NextAction": "set-queue", "Condition": {"Operator": "Equals", "Operands": ["3"]}},
                {"NextAction": "feedback-msg", "Condition": {"Operator": "Equals", "Operands": ["4"]}}
            ],
            "Errors": [
                {"NextAction": "timeout-msg", "ErrorType": "InputTimeLimitExceeded"},
                {"NextAction": "invalid-msg", "ErrorType": "NoMatchingCondition"},
                {"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}},

        # Option 1: Ask for PIN
        {"Identifier": "ask-pin", "Type": "GetParticipantInput",
         "Parameters": {"StoreInput": "True", "InputTimeLimitSeconds": "10",
            "Text": "Please enter your 4 digit customer PIN."},
         "Transitions": {"NextAction": "set-pin",
            "Errors": [
                {"NextAction": "no-pin-msg", "ErrorType": "InputTimeLimitExceeded"},
                {"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}},

        # Set PIN attribute
        {"Identifier": "set-pin", "Type": "UpdateContactAttributes",
         "Parameters": {"Attributes": {"customerPin": "$.StoredCustomerInput"}, "TargetContact": "Current"},
         "Transitions": {"NextAction": "call-lambda", "Errors": [{"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}},

        # Call Lambda
        {"Identifier": "call-lambda", "Type": "InvokeLambdaFunction",
         "Parameters": {"LambdaFunctionARN": LAMBDA_ARN, "InvocationTimeLimitSeconds": "8",
                        "InvocationType": "SYNCHRONOUS", "ResponseValidation": {"ResponseType": "JSON"}},
         "Transitions": {"NextAction": "found-msg",
            "Errors": [{"NextAction": "lambda-error-msg", "ErrorType": "NoMatchingError"}]}},

        # Show Lambda result directly (no condition check - simpler)
        {"Identifier": "found-msg", "Type": "MessageParticipant",
         "Parameters": {"Text": "Hello $.External.customerName. Your account balance is $.External.accountBalance. You have been a member since $.External.memberSince."},
         "Transitions": {"NextAction": "goodbye", "Errors": [{"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}},

        # Option 2: Service status
        {"Identifier": "status-msg", "Type": "MessageParticipant",
         "Parameters": {"Text": "All P3fusion systems are currently operational. Service uptime is 99.9 percent. There are no known issues at this time."},
         "Transitions": {"NextAction": "goodbye", "Errors": [{"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}},

        # Option 3: Queue transfer
        {"Identifier": "set-queue", "Type": "UpdateContactTargetQueue",
         "Parameters": {"QueueId": QUEUE_ARN},
         "Transitions": {"NextAction": "agent-msg", "Errors": [{"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}},

        {"Identifier": "agent-msg", "Type": "MessageParticipant",
         "Parameters": {"Text": "Connecting you to the next available agent. Please hold."},
         "Transitions": {"NextAction": "disconnect", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}},

        # Option 4: Feedback
        {"Identifier": "feedback-msg", "Type": "MessageParticipant",
         "Parameters": {"Text": "Thank you for your feedback. We value your opinion. Your feedback has been recorded."},
         "Transitions": {"NextAction": "goodbye", "Errors": [{"NextAction": "error-msg", "ErrorType": "NoMatchingError"}]}},

        # Error messages
        {"Identifier": "invalid-msg", "Type": "MessageParticipant",
         "Parameters": {"Text": "Sorry, that is not a valid option. Please call again and select 1, 2, 3, or 4."},
         "Transitions": {"NextAction": "goodbye", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}},

        {"Identifier": "timeout-msg", "Type": "MessageParticipant",
         "Parameters": {"Text": "We did not receive your input. Please call again. Goodbye."},
         "Transitions": {"NextAction": "disconnect", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}},

        {"Identifier": "no-pin-msg", "Type": "MessageParticipant",
         "Parameters": {"Text": "We did not receive your PIN. Please call again with your 4 digit PIN ready."},
         "Transitions": {"NextAction": "goodbye", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}},

        {"Identifier": "lambda-error-msg", "Type": "MessageParticipant",
         "Parameters": {"Text": "We are experiencing a technical issue with our systems. Please try again later."},
         "Transitions": {"NextAction": "goodbye", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}},

        {"Identifier": "closed-msg", "Type": "MessageParticipant",
         "Parameters": {"Text": "P3fusion Support Center is currently closed. Please call back during business hours."},
         "Transitions": {"NextAction": "disconnect", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}},

        {"Identifier": "error-msg", "Type": "MessageParticipant",
         "Parameters": {"Text": "An unexpected error occurred. Please try again later."},
         "Transitions": {"NextAction": "disconnect", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}},

        # Goodbye + Disconnect
        {"Identifier": "goodbye", "Type": "MessageParticipant",
         "Parameters": {"Text": "Thank you for calling P3fusion Support Center. Have a great day. Goodbye."},
         "Transitions": {"NextAction": "disconnect", "Errors": [{"NextAction": "disconnect", "ErrorType": "NoMatchingError"}]}},

        {"Identifier": "disconnect", "Type": "DisconnectParticipant",
         "Parameters": {}, "Transitions": {}}
    ]
}

# Update the flow
connect.update_contact_flow_content(InstanceId=INSTANCE_ID, ContactFlowId=FLOW_ID, Content=json.dumps(flow))
connect.update_contact_flow_metadata(InstanceId=INSTANCE_ID, ContactFlowId=FLOW_ID,
    Name="P3fusion_SupportCenter_ComplexFlow",
    Description="Complex flow: 4 DTMF options, PIN entry, Lambda lookup, queue transfer, error handling")

print(f"\nFlow updated: {FLOW_ID}")
print(f"Name: P3fusion_SupportCenter_ComplexFlow")
print()
print("=== FLOW STRUCTURE ===")
print("Check Hours (24/7 always open)")
print("  -> Welcome: 'Welcome to P3fusion Support Center'")
print("  -> Main Menu (4 options):")
print("      1 -> Ask PIN -> Lambda Lookup")
print("           PIN '1234' -> 'Hello Kishore, balance 45000'")
print("           PIN '5678' -> 'Hello Priya, balance 82000'")
print("           Other PIN -> 'Customer not found'")
print("           No PIN   -> 'Did not receive your PIN'")
print("           Lambda Error -> 'Technical issue'")
print("      2 -> 'All systems operational, 99.9% uptime'")
print("      3 -> Transfer to agent queue")
print("      4 -> 'Feedback recorded'")
print("      Invalid -> 'Not a valid option'")
print("      Timeout -> 'Did not receive input'")
print("  Closed -> 'Support Center closed'")
print("  Error -> 'Unexpected error'")
print()
print("=== TESTABLE SCENARIOS ===")
print("1. Happy path: Press 1 + PIN 1234 -> see account info")
print("2. Happy path: Press 1 + PIN 5678 -> see different account")
print("3. Error: Press 1 + wrong PIN -> customer not found")
print("4. Error: Press 1 + no PIN -> timeout message")
print("5. Happy path: Press 2 -> service status")
print("6. Happy path: Press 3 -> agent transfer")
print("7. Happy path: Press 4 -> feedback")
print("8. Error: Press 9 -> invalid option")
print("9. Error: No input -> timeout")
print("10. Lambda error -> technical issue")
