"""
main.py — AI Resume Screener FastAPI Application
"""

from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import tempfile, os, logging

from nlp_service.cv_pipeline import NLPPipeline, CandidateProfile
from nlp_service.cv_scorer import ResumeScorer, CandidateResult
from nlp_service.cv_extractor import extract
from auth import router as auth_router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title       = "AI Resume Screener",
    description = "BERT-powered CV ranking against job descriptions.",
    version     = "2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins  = ["*"],
    allow_methods  = ["*"],
    allow_headers  = ["*"],
)

# Include auth routes
app.include_router(auth_router)

pipeline: NLPPipeline | None = None
scorer:   ResumeScorer | None = None

@app.on_event("startup")
async def startup():
    global pipeline, scorer
    logger.info("Loading NLP pipeline...")
    pipeline = NLPPipeline()
    scorer   = ResumeScorer()
    logger.info("NLP service ready.")


class CandidateInput(BaseModel):
    id:   str
    text: str

class WeightsInput(BaseModel):
    skills:      float = 0.40
    experience:  float = 0.20
    education:   float = 0.15
    title:       float = 0.15
    soft_skills: float = 0.10

class AnalyzeRequest(BaseModel):
    job_description: str
    candidates:      list[CandidateInput]
    weights:         Optional[WeightsInput] = None

class SectionScoreOut(BaseModel):
    score:   float
    matched: list[str] = []
    missing: list[str] = []
    detail:  str = ""

class CandidateResultOut(BaseModel):
    candidate_id: str
    total_score:  float
    rank:         int
    explanation:  str
    breakdown:    dict[str, SectionScoreOut]

class AnalyzeResponse(BaseModel):
    total_candidates: int
    results:          list[CandidateResultOut]


def result_to_output(r: CandidateResult) -> CandidateResultOut:
    return CandidateResultOut(
        candidate_id = r.candidate_id,
        total_score  = round(r.total_score * 100, 1),
        rank         = r.rank,
        explanation  = r.explanation,
        breakdown    = {
            s: SectionScoreOut(
                score   = round(sc.score * 100, 1),
                matched = sc.matched,
                missing = sc.missing,
                detail  = sc.detail,
            ) for s, sc in r.breakdown.items()
        }
    )


@app.get("/health")
async def health():
    return {"status": "ok", "model_loaded": pipeline is not None}


@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze(request: AnalyzeRequest):
    if not pipeline or not scorer:
        raise HTTPException(status_code=503, detail="Service not ready.")
    if not request.candidates:
        raise HTTPException(status_code=400, detail="No candidates provided.")

    active_scorer = scorer
    if request.weights:
        w = request.weights
        active_scorer = ResumeScorer(weights={
            "skills": w.skills, "experience": w.experience,
            "education": w.education, "title": w.title,
            "soft_skills": w.soft_skills,
        })

    profiles = []
    for c in request.candidates:
        try:
            profiles.append(pipeline.process(c.id, c.text))
        except Exception as e:
            logger.warning(f"Failed {c.id}: {e}")

    if not profiles:
        raise HTTPException(status_code=422, detail="All candidates failed.")

    results = active_scorer.score_batch(request.job_description, profiles)
    return AnalyzeResponse(
        total_candidates = len(results),
        results          = [result_to_output(r) for r in results],
    )


@app.post("/analyze/files", response_model=AnalyzeResponse)
async def analyze_files(
    job_description:     str   = Form(...),
    weights_skills:      float = Form(0.40),
    weights_experience:  float = Form(0.20),
    weights_education:   float = Form(0.15),
    weights_title:       float = Form(0.15),
    weights_soft_skills: float = Form(0.10),
    files: list[UploadFile] = File(...),
):
    if not pipeline or not scorer:
        raise HTTPException(status_code=503, detail="Service not ready.")

    logger.info(f"Received {len(files)} file(s) for analysis...")

    active_scorer = ResumeScorer(weights={
        "skills": weights_skills, "experience": weights_experience,
        "education": weights_education, "title": weights_title,
        "soft_skills": weights_soft_skills,
    })

    profiles = []
    for upload in files:
        suffix = os.path.splitext(upload.filename)[1].lower()
        if suffix not in (".pdf", ".docx"):
            continue
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(await upload.read())
            tmp_path = tmp.name
        try:
            text    = extract(tmp_path)
            profile = pipeline.process(upload.filename, text)
            profiles.append(profile)
        except Exception as e:
            logger.warning(f"Failed {upload.filename}: {e}")
        finally:
            os.unlink(tmp_path)

    if not profiles:
        raise HTTPException(status_code=422, detail="No valid CV files processed.")

    results = active_scorer.score_batch(job_description, profiles)
    return AnalyzeResponse(
        total_candidates = len(results),
        results          = [result_to_output(r) for r in results],
    )