from dotenv import load_dotenv
import os
from pathlib import Path
env_path = Path(__file__).parent / ".env"

load_dotenv(env_path)

MODEL_ID = os.getenv("MODEL_ID")
SAGEMAKER_ROLE = os.getenv("SAGEMAKER_ROLE")
SAGEMAKER_BUCKET = os.getenv("SAGEMAKER_BUCKET")
INSTANCE_TYPE = os.getenv("INSTANCE_TYPE")
ACCESS_KEY = os.getenv("ACCESS_KEY")
SECRET_KEY = os.getenv("SECRET_KEY")
