import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(".env")

api_key = os.getenv("OPENAI_API_KEY")
base_url = os.getenv("AZURE_ENDPOINT")
model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

print("Testing API Key:", api_key[:10] + "...")
print("Endpoint:", base_url)
print("Model:", model)

try:
    client = OpenAI(
        api_key=api_key,
        base_url=base_url
    )
    
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "Hello, are you working?"}],
        max_tokens=10
    )
    print("Success! Response:", response.choices[0].message.content)
except Exception as e:
    print("Error:", str(e))
