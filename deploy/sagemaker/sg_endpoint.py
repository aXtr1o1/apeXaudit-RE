import boto3
from datetime import datetime

region = "ap-south-1"
sm_client = boto3.client("sagemaker", region_name=region)

endpoint_name = "apeXaudit-emotion-detection"
endpoint_config_name = "emotion-config-v1"

sm_client.create_endpoint(
    EndpointName=endpoint_name,
    EndpointConfigName=endpoint_config_name
)

print("Creating endpoint... wait 5–10 mins")