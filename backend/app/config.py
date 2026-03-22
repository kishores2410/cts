"""Configuration for Connect Test Studio backend."""

import os
from dotenv import load_dotenv

load_dotenv()

# AWS
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
BEDROCK_REGION = os.getenv("BEDROCK_REGION", "us-east-1")
BEDROCK_MODEL_ID = os.getenv("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-20250514-v1:0")

# Default Connect instance (p3fusion-learning)
DEFAULT_INSTANCE_ID = os.getenv("DEFAULT_INSTANCE_ID", "b31f0775-6592-4010-8ffc-abfe5dde9fa3")
