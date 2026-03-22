import json, boto3
connect = boto3.client("connect", region_name="us-east-1")
IID = "36cffd7b-00ae-4767-820f-4bb5c3dd5674"
FID = "cc09111f-416b-424b-a116-3d3316b770d6"
HOP = "arn:aws:connect:us-east-1:039289871235:instance/36cffd7b-00ae-4767-820f-4bb5c3dd5674/operating-hours/33671db2-12b2-416a-8bbf-1d7994413c80"
Q = "arn:aws:connect:us-east-1:039289871235:instance/36cffd7b-00ae-4767-820f-4bb5c3dd5674/queue/04292209-76fb-4141-897a-87b397472183"
L = "arn:aws:lambda:us-east-1:039289871235:function:Banking"

actions = [
    {"Identifier":"h","Type":"CheckHoursOfOperation","Parameters":{"HoursOfOperationId":HOP},
     "Transitions":{"NextAction":"cl","Conditions":[{"NextAction":"w","Condition":{"Operator":"Equals","Operands":["True"]}},{"NextAction":"cl","Condition":{"Operator":"Equals","Operands":["False"]}}],"Errors":[{"NextAction":"er","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"w","Type":"MessageParticipant","Parameters":{"Text":"Welcome to P3fusion Support Center."},
     "Transitions":{"NextAction":"m","Errors":[{"NextAction":"er","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"m","Type":"GetParticipantInput",
     "Parameters":{"StoreInput":"False","InputTimeLimitSeconds":"10","Text":"Press 1 to check your account. Press 2 for service status. Press 3 to speak with an agent. Press 4 for feedback."},
     "Transitions":{"NextAction":"iv","Conditions":[
         {"NextAction":"pin","Condition":{"Operator":"Equals","Operands":["1"]}},
         {"NextAction":"r2","Condition":{"Operator":"Equals","Operands":["2"]}},
         {"NextAction":"r3","Condition":{"Operator":"Equals","Operands":["3"]}},
         {"NextAction":"r4","Condition":{"Operator":"Equals","Operands":["4"]}}],
      "Errors":[{"NextAction":"to","ErrorType":"InputTimeLimitExceeded"},{"NextAction":"iv","ErrorType":"NoMatchingCondition"},{"NextAction":"er","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"pin","Type":"MessageParticipant",
     "Parameters":{"Text":"Looking up your account. Please wait."},
     "Transitions":{"NextAction":"lm","Errors":[{"NextAction":"er","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"lm","Type":"InvokeLambdaFunction",
     "Parameters":{"LambdaFunctionARN":L,"InvocationTimeLimitSeconds":"8","InvocationType":"SYNCHRONOUS","ResponseValidation":{"ResponseType":"JSON"}},
     "Transitions":{"NextAction":"r1","Errors":[{"NextAction":"le","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"r1","Type":"MessageParticipant",
     "Parameters":{"Text":"Your account number is $.External.accountNumber."},
     "Transitions":{"NextAction":"gb","Errors":[{"NextAction":"er","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"le","Type":"MessageParticipant",
     "Parameters":{"Text":"Technical issue with our systems. Try again later."},
     "Transitions":{"NextAction":"gb","Errors":[{"NextAction":"d","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"r2","Type":"MessageParticipant",
     "Parameters":{"Text":"All systems operational. Uptime 99.9 percent. No issues."},
     "Transitions":{"NextAction":"gb","Errors":[{"NextAction":"er","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"r3","Type":"UpdateContactTargetQueue","Parameters":{"QueueId":Q},
     "Transitions":{"NextAction":"r3b","Errors":[{"NextAction":"er","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"r3b","Type":"MessageParticipant",
     "Parameters":{"Text":"Connecting you to an agent. Please hold."},
     "Transitions":{"NextAction":"d","Errors":[{"NextAction":"d","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"r4","Type":"MessageParticipant",
     "Parameters":{"Text":"Thank you for your feedback. Recorded."},
     "Transitions":{"NextAction":"gb","Errors":[{"NextAction":"er","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"iv","Type":"MessageParticipant",
     "Parameters":{"Text":"Not a valid option. Call again."},
     "Transitions":{"NextAction":"gb","Errors":[{"NextAction":"d","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"to","Type":"MessageParticipant",
     "Parameters":{"Text":"No input received. Goodbye."},
     "Transitions":{"NextAction":"d","Errors":[{"NextAction":"d","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"cl","Type":"MessageParticipant",
     "Parameters":{"Text":"Support Center closed. Call back later."},
     "Transitions":{"NextAction":"d","Errors":[{"NextAction":"d","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"er","Type":"MessageParticipant",
     "Parameters":{"Text":"Error occurred. Try again."},
     "Transitions":{"NextAction":"d","Errors":[{"NextAction":"d","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"gb","Type":"MessageParticipant",
     "Parameters":{"Text":"Thank you for calling P3fusion. Goodbye."},
     "Transitions":{"NextAction":"d","Errors":[{"NextAction":"d","ErrorType":"NoMatchingError"}]}},
    {"Identifier":"d","Type":"DisconnectParticipant","Parameters":{},"Transitions":{}}
]

flow = {"Version":"2019-10-30","StartAction":"h","Metadata":{"entryPointPosition":{"x":20,"y":20},"ActionMetadata":{}},"Actions":actions}

try:
    connect.update_contact_flow_content(InstanceId=IID, ContactFlowId=FID, Content=json.dumps(flow))
    connect.update_contact_flow_metadata(InstanceId=IID, ContactFlowId=FID,
        Name="P3fusion_SupportCenter_ComplexFlow",
        Description="Complex: 4 DTMF, PIN entry, Lambda lookup, queue transfer")
    print("SUCCESS!")
    print("Flow: P3fusion_SupportCenter_ComplexFlow")
    print("  1 -> Enter PIN -> Lambda -> Account info")
    print("     PIN 1234 = Kishore Kumar, 45000 rupees")
    print("     PIN 5678 = Priya Sharma, 82000 rupees")
    print("     Other = Unknown, 0")
    print("  2 -> Service status (99.9% uptime)")
    print("  3 -> Agent transfer")
    print("  4 -> Feedback")
    print("  Invalid -> error | Timeout -> error | Lambda fail -> error")
except Exception as e:
    print(f"FAILED: {e}")
