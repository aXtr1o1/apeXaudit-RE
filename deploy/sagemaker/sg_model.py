import boto3
import sagemaker
from datetime import datetime

region = "ap-south-1"
account = boto3.client("sts").get_caller_identity()["Account"]

role = "arn:aws:iam::739275440091:role/apeXaudit-EmotionDetection"

model_name = f"emotion-model-{datetime.now().strftime('%H%M%S')}"

image_uri = f"763104351884.dkr.ecr.{region}.amazonaws.com/pytorch-inference:2.1.0-gpu-py310"

model_data =  "s3://apexaudit-emotion-detection/model/model.tar.gz"

sm_client = boto3.client("sagemaker", region_name=region)

response = sm_client.create_model(
    ModelName=model_name,
    ExecutionRoleArn=role,
    PrimaryContainer={
        "Image": image_uri,
        "ModelDataUrl": model_data,
        "Environment": {
            "SAGEMAKER_PROGRAM": "inference.py",  # inside tar.gz
        }
    }
)

print("Model created:", model_name)