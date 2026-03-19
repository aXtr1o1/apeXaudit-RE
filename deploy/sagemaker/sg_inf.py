import boto3
from config import ACCESS_KEY, SECRET_KEY
file_path = "/content/drive/MyDrive/model.tar.gz"

s3 = boto3.client(
    
                  
                  
    "s3",
    aws_access_key_id=ACCESS_KEY    ,
    aws_secret_access_key=SECRET_KEY,
    region_name="ap-south-1"
)

s3.upload_file(file_path, "apexaudit-emotion-detection", "model/model.tar.gz")

print("Uploaded successfully!")