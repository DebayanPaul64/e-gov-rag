from dotenv import load_dotenv
from google import genai

# Pull the API key from your local .env file
load_dotenv()

client = genai.Client()

print("Available Models:")
for model in client.models.list():
    print(model.name)