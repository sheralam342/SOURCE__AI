import os, json, re, uuid
from pathlib import Path
from datetime import datetime
import streamlit as st
from dotenv import load_dotenv
import fitz
from docx import Document

load_dotenv()
DATA_DIR = Path("workspace")
DATA_DIR.mkdir(exist_ok=True)
DB_FILE = DATA_DIR / "notebooks.json"

st.set_page_config(page_title="SourceWise AI", page_icon="📚", layout="wide")

def load_db():
    if DB_FILE.exists():
        try: return json.loads(DB_FILE.read_text(encoding="utf-8"))
        except Exception: pass
    return {"notebooks": []}

def save_db(db):
    DB_FILE.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")

def extract_text(upload):
    name = upload.name.lower()
    raw = upload.getvalue()
    if name.endswith(".pdf"):
        doc = fitz.open(stream=raw, filetype="pdf")
        return "\n".join(f"[Page {i+1}]\n{p.get_text()}" for i, p in enumerate(doc))
    if name.endswith(".docx"):
        import io
        doc = Document(io.BytesIO(raw))
        return "\n".join(p.text for p in doc.paragraphs)
    if name.endswith((".txt", ".md")):
        return raw.decode("utf-8", errors="replace")
    raise ValueError("Supported formats: PDF, DOCX, TXT, MD")

def chunks(text, size=1100, overlap=150):
    text = re.sub(r"\s+", " ", text).strip()
    out, start = [], 0
    while start < len(text):
        end = min(len(text), start + size)
        out.append(text[start:end])
        if end == len(text): break
        start = max(start + 1, end - overlap)
    return out

def retrieve(sources, question, limit=6):
    terms = set(re.findall(r"[a-zA-Z0-9]{3,}", question.lower()))
    ranked = []
    for src in sources:
        for i, chunk in enumerate(src.get("chunks", [])):
            words = set(re.findall(r"[a-zA-Z0-9]{3,}", chunk.lower()))
            score = len(terms & words)
            if score:
                ranked.append((score, src["name"], i, chunk))
    ranked.sort(key=lambda x: x[0], reverse=True)
    return ranked[:limit]

def call_ai(prompt, provider, model, api_key):
    if provider == "Gemini":
        from google import genai
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(model=model, contents=prompt)
        return response.text or "The model returned an empty response."
    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1")
    response = client.chat.completions.create(
        model=model,
        messages=[{"role":"user","content":prompt}],
        temperature=0.3
    )
    return response.choices[0].message.content

def active_notebook(db, notebook_id):
    return next((n for n in db["notebooks"] if n["id"] == notebook_id), None)

st.markdown("""
<style>
.block-container {padding-top: 1.5rem; max-width: 1500px;}
[data-testid="stSidebar"] {border-right: 1px solid rgba(120,120,120,.2);}
.hero {padding: 1.1rem 1.3rem; border: 1px solid rgba(120,120,120,.25); border-radius: 16px; margin-bottom: 1rem;}
.small-muted {color: #888; font-size: .88rem;}
</style>
""", unsafe_allow_html=True)

db = load_db()
if "selected_id" not in st.session_state:
    st.session_state.selected_id = db["notebooks"][0]["id"] if db["notebooks"] else None
if "chat_history" not in st.session_state: st.session_state.chat_history = []

with st.sidebar:
    st.title("📚 SourceWise AI")
    st.caption("Your personal source-grounded research workspace")
    if st.button("＋ New notebook", use_container_width=True):
        st.session_state.create_notebook = True
    if st.session_state.get("create_notebook"):
        with st.form("new_notebook"):
            name = st.text_input("Notebook name", placeholder="e.g. Cybersecurity Fundamentals")
            submitted = st.form_submit_button("Create notebook", use_container_width=True)
            if submitted and name.strip():
                item = {"id": str(uuid.uuid4()), "name": name.strip(), "sources": [], "notes": [], "created": datetime.now().isoformat()}
                db["notebooks"].append(item); save_db(db)
                st.session_state.selected_id = item["id"]
                st.session_state.chat_history = []
                st.session_state.create_notebook = False
                st.rerun()
    st.divider()
    st.caption("YOUR NOTEBOOKS")
    for nb in db["notebooks"]:
        if st.button(("▣ " if nb["id"] == st.session_state.selected_id else "□ ") + nb["name"], key=nb["id"], use_container_width=True):
            st.session_state.selected_id = nb["id"]
            st.session_state.chat_history = []
            st.rerun()
    st.divider()
    st.caption("AI PROVIDER")
    provider = st.selectbox("Provider", ["Gemini", "Groq"])
    default_model = "gemini-2.5-flash" if provider == "Gemini" else "llama-3.3-70b-versatile"
    model = st.text_input("Model", value=default_model)
    env_key = os.getenv("GEMINI_API_KEY" if provider == "Gemini" else "GROQ_API_KEY", "")
    api_key = st.text_input("API key", value=env_key, type="password", help="Your key stays in this local app session. Do not share it.")
    st.caption("Keys can also be stored in a local .env file.")

nb = active_notebook(db, st.session_state.selected_id) if st.session_state.selected_id else None

st.markdown('<div class="hero"><h1 style="margin:0">Research, understand, remember.</h1><div class="small-muted">Upload your sources. Ask questions. Turn information into useful study material.</div></div>', unsafe_allow_html=True)

if not nb:
    st.info("Create your first notebook from the left sidebar to get started.")
    st.markdown("### What you can do")
    c1,c2,c3 = st.columns(3)
    c1.markdown("**1. Add sources**\n\nUpload your course notes, PDFs, reports or documents.")
    c2.markdown("**2. Ask questions**\n\nGet answers grounded in the material you supplied.")
    c3.markdown("**3. Study smarter**\n\nCreate summaries, revision guides and practice questions.")
    st.stop()

top1, top2 = st.columns([3,1])
with top1:
    st.subheader(nb["name"])
    st.caption(f"{len(nb['sources'])} source(s) · {len(nb['notes'])} saved note(s)")
with top2:
    if st.button("Delete notebook", type="secondary"):
        db["notebooks"] = [x for x in db["notebooks"] if x["id"] != nb["id"]]
        save_db(db); st.session_state.selected_id = db["notebooks"][0]["id"] if db["notebooks"] else None
        st.session_state.chat_history = []; st.rerun()

tabs = st.tabs(["💬 Chat", "📄 Sources", "✨ Studio", "📝 Notes"])

with tabs[1]:
    st.markdown("### Add sources")
    files = st.file_uploader("Upload PDF, DOCX, TXT or Markdown files", type=["pdf","docx","txt","md"], accept_multiple_files=True)
    if st.button("Add selected sources", disabled=not files):
        added = 0
        for f in files:
            if any(s["name"] == f.name for s in nb["sources"]): continue
            try:
                content = extract_text(f)
                if not content.strip(): st.warning(f"No readable text found in {f.name}."); continue
                nb["sources"].append({"id":str(uuid.uuid4()),"name":f.name,"text":content,"chunks":chunks(content),"added":datetime.now().isoformat()})
                added += 1
            except Exception as e: st.error(f"Could not read {f.name}: {e}")
        save_db(db); st.success(f"Added {added} source(s)."); st.rerun()
    st.divider()
    if not nb["sources"]: st.info("Your source list is empty.")
    for src in nb["sources"]:
        with st.expander(f"📄 {src['name']} · {len(src['chunks'])} text sections"):
            st.write(src["text"][:2500] + ("…" if len(src["text"]) > 2500 else ""))
            if st.button("Remove source", key="remove_"+src["id"]):
                nb["sources"] = [s for s in nb["sources"] if s["id"] != src["id"]]
                save_db(db); st.rerun()

with tabs[0]:
    st.markdown("### Ask your sources")
    for msg in st.session_state.chat_history:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
    question = st.chat_input("Ask a question about your uploaded sources…", disabled=not nb["sources"])
    if not nb["sources"]: st.info("Add at least one source in the Sources tab before starting a chat.")
    if question:
        if not api_key:
            st.error(f"Add your {provider} API key in the sidebar or local .env file.")
        else:
            st.session_state.chat_history.append({"role":"user","content":question})
            with st.chat_message("user"): st.markdown(question)
            matches = retrieve(nb["sources"], question)
            if not matches:
                context = "No strong keyword matches were found. Explain that the answer may not be present in the supplied sources."
            else:
                context = "\n\n".join(f"[Source: {name}, section {idx+1}]\n{chunk}" for _,name,idx,chunk in matches)
            prompt = f"""You are a careful research assistant. Answer using ONLY the supplied source excerpts.
If the excerpts do not contain the answer, say so clearly. Do not invent facts.
Cite claims inline using [Source: filename, section N]. Distinguish direct evidence from reasonable explanation.
\nSOURCE EXCERPTS:\n{context}\n\nQUESTION:\n{question}"""
            with st.chat_message("assistant"):
                with st.spinner("Reading your sources and preparing an answer…"):
                    try:
                        answer = call_ai(prompt, provider, model, api_key)
                        st.markdown(answer)
                        st.session_state.chat_history.append({"role":"assistant","content":answer})
                    except Exception as e:
                        st.error(f"AI request failed: {e}")
                        st.caption("Check your API key, model name and internet connection.")

with tabs[2]:
    st.markdown("### Studio")
    st.caption("Create learning materials from the sources in this notebook.")
    if not nb["sources"]:
        st.info("Add sources first to use Studio.")
    else:
        tool = st.selectbox("Choose an output", ["Study guide", "Short summary", "Practice quiz", "Flashcards", "Key concepts"])
        focus = st.text_input("Optional focus", placeholder="e.g. Chapter 2, networking protocols, exam revision")
        if st.button("Generate", type="primary"):
            if not api_key: st.error(f"Add your {provider} API key in the sidebar.")
            else:
                excerpts = []
                for src in nb["sources"]:
                    for i,ch in enumerate(src["chunks"][:8]):
                        excerpts.append(f"[{src['name']} · section {i+1}] {ch}")
                context = "\n\n".join(excerpts)[:18000]
                instructions = {
                    "Study guide":"Create a structured study guide with headings, simple explanations, key terms, examples and a short revision checklist.",
                    "Short summary":"Write a concise, accurate summary with the main ideas and important details.",
                    "Practice quiz":"Create 10 questions of mixed difficulty. Include four options for MCQs and provide an answer key with brief explanations at the end.",
                    "Flashcards":"Create 12 question-and-answer flashcards. Keep each answer concise and faithful to the sources.",
                    "Key concepts":"List and explain the most important concepts, relationships and terms in the sources."
                }[tool]
                prompt=f"""Use only the source material below. If information is missing, say so. Cite relevant source filenames and section numbers. {instructions[tool]}
Focus: {focus or 'the complete notebook'}\n\nSOURCES:\n{context}"""
                with st.spinner("Generating learning material…"):
                    try:
                        result=call_ai(prompt,provider,model,api_key)
                        st.markdown(result)
                        if st.button("Save this output as a note", key="save_"+tool):
                            nb["notes"].append({"id":str(uuid.uuid4()),"title":tool+" — "+(focus or "All sources"),"content":result,"created":datetime.now().isoformat()})
                            save_db(db); st.success("Saved to Notes.")
                    except Exception as e: st.error(f"Generation failed: {e}")

with tabs[3]:
    st.markdown("### Notebook notes")
    with st.form("add_note"):
        note_title=st.text_input("Note title")
        note_body=st.text_area("Write a note", height=120)
        save_note=st.form_submit_button("Save note")
        if save_note and note_body.strip():
            nb["notes"].append({"id":str(uuid.uuid4()),"title":note_title.strip() or "Untitled note","content":note_body.strip(),"created":datetime.now().isoformat()})
            save_db(db); st.success("Note saved."); st.rerun()
    st.divider()
    if not nb["notes"]: st.info("No notes saved yet.")
    for note in reversed(nb["notes"]):
        with st.expander(note["title"]):
            st.write(note["content"])
            if st.button("Delete note",key="delnote_"+note["id"]):
                nb["notes"]=[n for n in nb["notes"] if n["id"]!=note["id"]]
                save_db(db); st.rerun()

st.divider()
st.caption("SourceWise AI is an independent learning project inspired by source-grounded notebook tools. It is not affiliated with Google NotebookLM.")
