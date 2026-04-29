"""
portal.py — AI Resume Screener Web Portal
Run with: streamlit run portal.py
"""

import streamlit as st
import requests
import pandas as pd
import io
import uuid
from datetime import datetime

API_URL = "http://127.0.0.1:8000"

st.set_page_config(
    page_title="AI Resume Screener",
    page_icon="🎯",
    layout="wide",
)

if "jobs"           not in st.session_state: st.session_state.jobs           = {}
if "results"        not in st.session_state: st.session_state.results        = {}
if "current_job_id" not in st.session_state: st.session_state.current_job_id = None

def check_backend() -> bool:
    try:
        r = requests.get(f"{API_URL}/health", timeout=3)
        return r.ok and r.json().get("model_loaded", False)
    except Exception:
        return False

def analyze_files(job: dict, uploaded_files) -> dict | None:
    files = []
    for f in uploaded_files:
        f.seek(0)
        content  = f.read()
        mimetype = f.type if f.type else (
            "application/pdf" if f.name.endswith(".pdf")
            else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        files.append(("files", (f.name, content, mimetype)))

    w = job["weights"]
    data = {
        "job_description":     job["description"],
        "weights_skills":      str(w["skills"]),
        "weights_experience":  str(w["experience"]),
        "weights_education":   str(w["education"]),
        "weights_title":       str(w["title"]),
        "weights_soft_skills": str(w["soft_skills"]),
    }

    try:
        r = requests.post(f"{API_URL}/analyze/files",
                          data=data, files=files, timeout=180)
        if r.ok:
            return r.json()
        else:
            st.error(f"API error {r.status_code}: {r.text}")
            return None
    except requests.exceptions.ConnectionError:
        st.error("Cannot reach the Python API. Make sure uvicorn is running in the other window.")
        return None
    except Exception as e:
        st.error(f"Unexpected error: {e}")
        return None

def results_to_dataframe(results: list) -> pd.DataFrame:
    rows = []
    for r in results:
        bd = r.get("breakdown", {})
        rows.append({
            "Rank":            r["rank"],
            "Candidate":       r["candidate_id"],
            "Total Score (%)": r["total_score"],
            "Skills (%)":      bd.get("skills",     {}).get("score", 0),
            "Experience (%)":  bd.get("experience", {}).get("score", 0),
            "Education (%)":   bd.get("education",  {}).get("score", 0),
            "Matched Skills":  ", ".join(bd.get("skills", {}).get("matched", [])[:5]),
            "Missing Skills":  ", ".join(bd.get("skills", {}).get("missing", [])[:5]),
            "Explanation":     r["explanation"],
        })
    return pd.DataFrame(rows)

def export_excel(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Ranked Candidates")
        ws = writer.sheets["Ranked Candidates"]
        for col in ws.columns:
            max_len = max(len(str(cell.value or "")) for cell in col) + 4
            ws.column_dimensions[col[0].column_letter].width = min(max_len, 50)
    return buf.getvalue()

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
with st.sidebar:
    st.title("🎯 Resume Screener")
    st.divider()
    if check_backend():
        st.success("API online ✓", icon="🟢")
    else:
        st.error("API offline — start FastAPI first", icon="🔴")
        st.code("uvicorn main:app --reload --host 0.0.0.0")
    st.divider()
    page = st.radio("Navigation", ["📋 Create Job","📁 Upload & Analyze","📊 Results","📥 Export"], label_visibility="collapsed")
    if st.session_state.jobs and page != "📋 Create Job":
        st.divider()
        st.caption("Active job")
        job_options = {jid: jdata["title"] for jid, jdata in st.session_state.jobs.items()}
        selected = st.selectbox("Select job", options=list(job_options.keys()),
                                format_func=lambda x: job_options[x], label_visibility="collapsed")
        st.session_state.current_job_id = selected

# ---------------------------------------------------------------------------
# Page 1 — Create Job
# ---------------------------------------------------------------------------
if page == "📋 Create Job":
    st.title("📋 Create Screening Job")
    col1, col2 = st.columns([3, 2])
    with col1:
        st.subheader("Job Details")
        job_title       = st.text_input("Job Title", placeholder="e.g. Senior Python Developer")
        job_description = st.text_area("Job Description",
            placeholder="Paste the full job description here...\nInclude required skills, experience and qualifications.",
            height=280)
    with col2:
        st.subheader("Scoring Weights")
        st.caption("Must total 100%")
        skills_w = st.slider("Skills match",        0, 100, 40, step=5)
        exp_w    = st.slider("Years of experience", 0, 100, 20, step=5)
        edu_w    = st.slider("Education / degrees", 0, 100, 15, step=5)
        title_w  = st.slider("Job title relevance", 0, 100, 15, step=5)
        soft_w   = st.slider("Soft skills",         0, 100, 10, step=5)
        total = skills_w + exp_w + edu_w + title_w + soft_w
        if total == 100:
            st.success(f"Total: {total}% ✓")
        else:
            st.error(f"Total: {total}% — must equal 100%")
    st.divider()
    if st.button("💾 Save Job & Go to Upload", type="primary",
                 disabled=(not job_title or not job_description or total != 100)):
        job_id = str(uuid.uuid4())[:8]
        st.session_state.jobs[job_id] = {
            "title": job_title, "description": job_description,
            "weights": {"skills": skills_w/100, "experience": exp_w/100,
                        "education": edu_w/100, "title": title_w/100, "soft_skills": soft_w/100},
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        st.session_state.current_job_id = job_id
        st.success(f"Job '{job_title}' created!")
        st.rerun()

# ---------------------------------------------------------------------------
# Page 2 — Upload & Analyze
# ---------------------------------------------------------------------------
elif page == "📁 Upload & Analyze":
    st.title("📁 Upload CVs")
    if not st.session_state.jobs:
        st.warning("No jobs yet — create a job first."); st.stop()
    job_id = st.session_state.current_job_id
    job    = st.session_state.jobs.get(job_id)
    if not job:
        st.warning("Select a job from the sidebar."); st.stop()

    st.caption(f"Job: **{job['title']}**")
    w = job["weights"]
    wcols = st.columns(5)
    for col, label, val in zip(wcols,
        ["Skills","Experience","Education","Title","Soft Skills"],
        [w["skills"],w["experience"],w["education"],w["title"],w["soft_skills"]]):
        col.metric(label, f"{int(val*100)}%")

    st.divider()
    uploaded_files = st.file_uploader(
        "Upload CV files (PDF or DOCX)", type=["pdf","docx"],
        accept_multiple_files=True, help="Upload up to 100 CV files at once")

    if uploaded_files:
        st.success(f"✅ {len(uploaded_files)} file(s) ready")
        with st.expander("Show selected files"):
            for f in uploaded_files:
                st.write(f"📄 {f.name} ({round(f.size/1024,1)} KB)")
        st.divider()
        if st.button("🚀 Analyze & Rank CVs", type="primary"):
            with st.spinner(f"Analyzing {len(uploaded_files)} CV(s) — please wait..."):
                response = analyze_files(job, uploaded_files)
            if response and response.get("total_candidates", 0) > 0:
                st.session_state.results[job_id] = response
                st.success(f"✅ Done! {response['total_candidates']} candidates ranked.")
                st.balloons()
                st.info("👉 Go to **📊 Results** in the sidebar to see the rankings.")
            elif response and response.get("total_candidates", 0) == 0:
                st.error("No candidates were processed. Check that files are valid PDF or DOCX.")
            else:
                st.error("Analysis failed. Check that the FastAPI server is running and check the uvicorn window for errors.")
    else:
        st.info("⬆️ Upload at least one PDF or DOCX file above.")

# ---------------------------------------------------------------------------
# Page 3 — Results
# ---------------------------------------------------------------------------
elif page == "📊 Results":
    st.title("📊 Ranked Candidates")
    if not st.session_state.jobs:
        st.warning("No jobs yet."); st.stop()
    job_id = st.session_state.current_job_id
    job    = st.session_state.jobs.get(job_id)
    if not job:
        st.warning("Select a job from the sidebar."); st.stop()
    results = st.session_state.results.get(job_id)
    if not results:
        st.info("No results yet. Upload and analyze CVs first."); st.stop()

    st.caption(f"Job: **{job['title']}** — {results['total_candidates']} candidates")
    st.divider()

    top3   = results["results"][:3]
    medals = ["🥇","🥈","🥉"]
    mcols  = st.columns(min(3, len(top3)))
    for col, r, medal in zip(mcols, top3, medals):
        col.metric(f"{medal} Rank #{r['rank']}", f"{r['total_score']}%", r["candidate_id"])

    st.divider()

    for r in results["results"]:
        score = r["total_score"]
        icon  = "🟢" if score >= 60 else "🟡" if score >= 35 else "🔴"
        with st.expander(f"{icon} Rank #{r['rank']} — {r['candidate_id']} — {score}%",
                         expanded=r["rank"] <= 3):
            st.caption(r["explanation"])
            bd       = r.get("breakdown", {})
            sections = ["skills","experience","education","title","soft_skills"]
            labels   = ["Skills","Experience","Education","Title","Soft Skills"]
            for section, label in zip(sections, labels):
                s = bd.get(section, {}).get("score", 0)
                st.progress(int(s)/100, text=f"{label}: {s}%")
            matched = bd.get("skills",{}).get("matched",[])
            missing = bd.get("skills",{}).get("missing",[])
            c1, c2  = st.columns(2)
            with c1:
                if matched:
                    st.markdown("**✅ Matched skills**")
                    st.markdown(" · ".join(f"`{s}`" for s in matched[:8]))
            with c2:
                if missing:
                    st.markdown("**❌ Missing skills**")
                    st.markdown(" · ".join(f"`{s}`" for s in missing[:8]))

# ---------------------------------------------------------------------------
# Page 4 — Export
# ---------------------------------------------------------------------------
elif page == "📥 Export":
    st.title("📥 Export Results")
    if not st.session_state.jobs:
        st.warning("No jobs yet."); st.stop()
    job_id  = st.session_state.current_job_id
    job     = st.session_state.jobs.get(job_id)
    if not job:
        st.warning("Select a job from the sidebar."); st.stop()
    results = st.session_state.results.get(job_id)
    if not results:
        st.info("No results yet. Upload and analyze CVs first."); st.stop()

    df = results_to_dataframe(results["results"])
    st.subheader("Preview")
    st.dataframe(df, use_container_width=True, hide_index=True)
    st.divider()

    filename = f"results_{job['title'].replace(' ','_')}_{datetime.now().strftime('%Y%m%d_%H%M')}"
    c1, c2   = st.columns(2)
    with c1:
        st.download_button("📊 Download Excel", export_excel(df),
            file_name=filename+".xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary", use_container_width=True)
    with c2:
        st.download_button("📄 Download CSV", df.to_csv(index=False).encode("utf-8"),
            file_name=filename+".csv", mime="text/csv", use_container_width=True)