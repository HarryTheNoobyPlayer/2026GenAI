from fastapi import APIRouter, HTTPException
from app.models.schemas import InterpretRequest, InterpretResponse
from app.services.interpreter import interpret

router = APIRouter(prefix="/interpret", tags=["interpret"])


@router.post("", response_model=InterpretResponse)
def interpret_request(body: InterpretRequest) -> InterpretResponse:
    try:
        profile = interpret(body.text)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not parse request: {exc}")
    return InterpretResponse(profile=profile, raw_text=body.text)
