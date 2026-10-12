from pydantic import BaseModel
from typing import List

class LoginRequest(BaseModel):
    user_id: str
    password: str = "password"  # Included for API structure, but we will accept any string for now since we trust existing DB users

class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    user_id: str
    full_name: str
    allowed_branches: List[str]

class ChatRequest(BaseModel):
    message: str

class QuickQuestionRequest(BaseModel):
    question_id: str
