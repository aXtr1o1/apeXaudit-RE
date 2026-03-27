import boto3
import base64
import json
from config import ACCESS_KEY, SECRET_KEY
import time
start_time = time.time()
runtime = boto3.client("runtime.sagemaker", 
    region_name="ap-south-1"   ,
     aws_access_key_id=ACCESS_KEY,
    aws_secret_access_key=SECRET_KEY)

with open("C:/Users/praga/Downloads/AudioTTS/116_288045_000003_000000.wav", "rb") as f:
    audio_bytes = f.read()

payload = base64.b64encode(audio_bytes).decode()

response = runtime.invoke_endpoint(
    EndpointName="apeXaudit-emotion-detection",
    ContentType="application/json",
    Body=json.dumps({"audio": payload})
)
end_time = time.time()
time_taken = end_time - start_time
print("Time taken: ", time_taken,"seconds")
res=json.loads(response["Body"].read().decode())
print("Emotion: ",res[0]["label"])

