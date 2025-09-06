import boto3
import base64
import json
import os
from dotenv import load_dotenv
load_dotenv()

aws_access_key_id = os.getenv("AWS_ACCESS_KEY_ID")
aws_secret_access_key = os.getenv("AWS_SECRET_ACCESS_KEY")

sm_runtime = boto3.client(
    "sagemaker-runtime",
    region_name="us-east-1",
    aws_access_key_id=aws_access_key_id,
    aws_secret_access_key=aws_secret_access_key
)


endpoint_name = "huggingface-pytorch-inference-2025-09-06-09-20-51-075"

# Load audio file
with open("C:/Users/Dharani/Desktop/aXtr/InPerson-ReviewSys/api/archive/AudioWAV/1001_DFA_ANG_XX.wav", "rb") as f:
    payload = f.read()

# Invoke the endpoint
response = sm_runtime.invoke_endpoint(
    EndpointName=endpoint_name,
    ContentType="audio/mpeg",   # or audio/x-audio, depending on what works for your model
    Body=payload
)

# Parse the JSON response
result = json.loads(response["Body"].read())
print(result)
