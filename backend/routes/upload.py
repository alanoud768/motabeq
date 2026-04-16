from fastapi import APIRouter, UploadFile, File
from pydantic import BaseModel
from backend.services.nuha_service import analyze_with_nuha, check_nuha_connection
from backend.services.pdf_service import extract_text_from_pdf

router = APIRouter()

class InputData(BaseModel):
    text: str

@router.post("/analyze")
async def analyze(data: InputData):
    return analyze_with_nuha(data.text)


@router.get("/debug/model")
async def debug_model():
    return check_nuha_connection()

@router.post("/upload-pdf")
async def upload_pdf(file: UploadFile = File(...)):
    file_bytes = await file.read()

    text, pages = extract_text_from_pdf(file_bytes)

    result = analyze_with_nuha(text)

    return {
        "pages": pages,
        "extracted_text": text[:1000],
        "analysis_result": result
    }
