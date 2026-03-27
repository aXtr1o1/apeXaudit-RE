from datetime import datetime
import boto3

region = "ap-south-1"
sm_client = boto3.client("sagemaker", region_name=region)
model_name = "emotion-model-123556"
endpoint_config_name = "emotion-config-v1"

sm_client.create_endpoint_config(
    EndpointConfigName=endpoint_config_name,
    ProductionVariants=[
        {
            "VariantName": "AllTraffic",
            "ModelName": model_name,
            "InstanceType": "ml.g4dn.xlarge",
            "InitialInstanceCount": 1,
        }
    ]
)

print("Endpoint config created")