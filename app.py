import os
import io
import json
import re
import uuid
from pathlib import Path
from datetime import datetime

import streamlit as st
import fitz
from docx import Document
from dotenv import load_dotenv
import pytesseract
from PIL import Image
from io import BytesIO

# =========================================================
# 1. APPLICATION CONFIGURATION
# =========================================================

load_dotenv()

DATA_DIR = Path("workspace")
DATA_DIR.mkdir(exist_ok=True)

DB_FILE = DATA_DIR / "notebooks.json"

st.set_page_config(
    page_title="SourceWise AI",
    page_icon="📚",
    layout="wide",
    initial_sidebar_state="expanded"
)

# =========================================================
# 2. DATABASE FUNCTIONS
# =========================================================

def load_db():
    if DB_FILE.exists():
        try:
            db = json.loads(DB_FILE.read_text(encoding="utf-8"))

            if "notebooks" not in db:
                db["notebooks"] = []

            return db

        except Exception:
            st.warning("Your notebook database could not be read.")

    return {"notebooks": []}


def save_db(db):
    DB_FILE.write_text(
        json.dumps(db, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


def active_notebook(db, notebook_id):
    return next(
        (n for n in db["notebooks"] if n["id"] == notebook_id),
        None
    )


# =========================================================
# 3. DOCUMENT EXTRACTION
# =========================================================


def extract_text(upload, ocr_language="eng", progress_callback=None):
    """
    Extract text from PDF, DOCX, TXT and Markdown files.

    PDF pages use normal text extraction first. OCR is used only when
    the page has little or no selectable text.
    """
    filename = upload.name.lower()

    if filename.endswith(".pdf"):
        all_pages = []

        # The context manager closes the PDF even if extraction fails.
        with fitz.open(
            stream=upload.getvalue(),
            filetype="pdf"
        ) as pdf:

            total_pages = len(pdf)

            for page_number, page in enumerate(pdf, start=1):
                # First try selectable PDF text.
                extracted_text = page.get_text("text", sort=True).strip()

                # Remove the repeated watermark.
                clean_text = re.sub(
                    r"perfect24u\\.com",
                    "",
                    extracted_text,
                    flags=re.IGNORECASE
                ).strip()

                used_ocr = False

                # OCR only pages that do not contain enough readable text.
                if len(clean_text) < 100:
                    used_ocr = True

                    # A 1.5x grayscale image is usually sufficient for
                    # textbook OCR and is faster/smaller than 2x colour.
                    pix = page.get_pixmap(
                        matrix=fitz.Matrix(1.5, 1.5),
                        colorspace=fitz.csGRAY,
                        alpha=False
                    )

                    image_bytes = pix.tobytes("png")
                    image = Image.open(BytesIO(image_bytes))

                    ocr_text = pytesseract.image_to_string(
                        image,
                        lang=ocr_language,
                        config="--oem 1 --psm 3"
                    ).strip()

                    ocr_text = re.sub(
                        r"perfect24u\\.com",
                        "",
                        ocr_text,
                        flags=re.IGNORECASE
                    ).strip()

                    text = ocr_text if len(ocr_text) > len(clean_text) else clean_text
                else:
                    text = clean_text

                if text:
                    all_pages.append(f"[Page {page_number}]\\n{text}")

                if progress_callback:
                    progress_callback(page_number, total_pages, used_ocr)

        return "\\n\\n".join(all_pages)

    elif filename.endswith(".docx"):
        doc = Document(upload)
        return "\\n".join(
            paragraph.text for paragraph in doc.paragraphs
        )

    elif filename.endswith((".txt", ".md")):
        return upload.getvalue().decode(
            "utf-8",
            errors="ignore"
        )

    return ""


# =========================================================
# 4. DOCUMENT CHUNKING
# =========================================================

def chunks(text, size=1600, overlap=200):
    """
    Split documents into manageable sections.
    Preserve PDF page labels.
    """

    pages = re.split(
        r"(?=\[Page\s+\d+\])",
        text,
        flags=re.IGNORECASE
    )

    output = []

    for page in pages:
        page = re.sub(r"[ \t]+", " ", page).strip()

        if not page:
            continue

        start = 0

        while start < len(page):

            end = min(len(page), start + size)

            section = page[start:end].strip()

            if section:
                output.append(section)

            if end >= len(page):
                break

            start = end - overlap

    return output


# =========================================================
# 5. UNIT AND CHAPTER DETECTION
# =========================================================

ROMAN_NUMERALS = {
    "i": 1,
    "ii": 2,
    "iii": 3,
    "iv": 4,
    "v": 5,
    "vi": 6,
    "vii": 7,
    "viii": 8,
    "ix": 9,
    "x": 10,
    "xi": 11,
    "xii": 12,
    "xiii": 13,
    "xiv": 14,
    "xv": 15
}


def number_value(value):
    value = value.lower()

    if value.isdigit():
        return int(value)

    return ROMAN_NUMERALS.get(value)


def find_unit_section(text, requested_number):
    """
    Find a requested unit or chapter and return its text
    until the next detected unit or chapter heading.
    """

    heading_pattern = re.compile(
        r"^\s*(?:unit|chapter|lesson)\s*[-:.)]*\s*"
        r"(\d+|[ivxlcdm]+)\b.*$",
        re.IGNORECASE | re.MULTILINE
    )

    headings = list(heading_pattern.finditer(text))

    for index, heading in enumerate(headings):

        number = number_value(heading.group(1))

        if number == requested_number:

            start = heading.start()

            if index + 1 < len(headings):
                end = headings[index + 1].start()
            else:
                end = len(text)

            return text[start:end].strip()

    return None


def detect_units(text):
    pattern = re.compile(
        r"^\s*(?:unit|chapter|lesson)\s*[-:.)]*\s*"
        r"(\d+|[ivxlcdm]+)\b.*$",
        re.IGNORECASE | re.MULTILINE
    )

    found = []

    for match in pattern.finditer(text):

        number = number_value(match.group(1))

        if number is not None:
            heading = match.group(0).strip()

            found.append({
                "number": number,
                "heading": heading
            })

    return found


def get_requested_unit(question):
    question = question.lower()

    match = re.search(
        r"\b(?:unit|chapter|lesson)\s*[-:]?\s*"
        r"(\d+|[ivxlcdm]+)\b",
        question
    )

    if match:
        return number_value(match.group(1))

    return None


# =========================================================
# 6. IMPROVED SEARCH SYSTEM
# =========================================================

STOP_WORDS = {
    "the", "and", "for", "that", "this", "with",
    "what", "when", "where", "which", "who",
    "how", "why", "are", "was", "were", "is",
    "in", "on", "at", "to", "of", "a", "an",
    "me", "my", "your", "please", "give", "make",
    "write", "explain", "tell", "about", "from",
    "can", "you", "could", "would", "should",
    "summarize", "summary"
}


def normalize_words(text):
    text = text.lower()

    replacements = {
        "unit ten": "unit 10",
        "unit one": "unit 1",
        "unit two": "unit 2",
        "unit three": "unit 3",
        "unit four": "unit 4",
        "unit five": "unit 5",
        "unit six": "unit 6",
        "unit seven": "unit 7",
        "unit eight": "unit 8",
        "unit nine": "unit 9",
        "chapter ten": "chapter 10"
    }

    for old, new in replacements.items():
        text = text.replace(old, new)

    return re.findall(r"[a-z0-9]+", text)


def retrieve(sources, question, limit=10):

    requested_unit = get_requested_unit(question)

    # First, search for a complete requested unit.
    if requested_unit is not None:

        unit_results = []

        for src in sources:

            full_text = src.get("text", "")

            section = find_unit_section(
                full_text,
                requested_unit
            )

            if section:

                section_chunks = chunks(section)

                for i, chunk in enumerate(section_chunks):

                    unit_results.append((
                        100 - i,
                        src["name"],
                        i,
                        chunk
                    ))

        if unit_results:
            return unit_results

    # Otherwise use keyword-based relevance scoring.

    query_words = [
        word for word in normalize_words(question)
        if word not in STOP_WORDS
    ]

    if not query_words:
        query_words = normalize_words(question)

    query_terms = set(query_words)

    ranked = []

    for src in sources:

        source_chunks = src.get("chunks", [])

        for i, chunk in enumerate(source_chunks):

            chunk_words = normalize_words(chunk)
            chunk_terms = set(chunk_words)

            score = 0

            for term in query_terms:

                if term in chunk_terms:
                    score += 3

                elif any(
                    len(term) >= 5 and
                    (term in word or word in term)
                    for word in chunk_terms
                ):
                    score += 1

            # Give additional importance to exact phrases.

            normalized_question = " ".join(query_words)

            if normalized_question and normalized_question in " ".join(chunk_words):
                score += 8

            if score > 0:

                ranked.append((
                    score,
                    src["name"],
                    i,
                    chunk
                ))

    ranked.sort(
        key=lambda item: item[0],
        reverse=True
    )

    return ranked[:limit]


# =========================================================
# 7. AI PROVIDER
# =========================================================

def call_ai(prompt, provider, model, api_key):

    if provider == "Gemini":

        from google import genai

        client = genai.Client(api_key=api_key)

        response = client.models.generate_content(
            model=model,
            contents=prompt
        )

        return response.text or "The AI returned an empty response."

    else:

        from openai import OpenAI

        client = OpenAI(
            api_key=api_key,
            base_url="https://api.groq.com/openai/v1"
        )

        response = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            temperature=0.3
        )

        return response.choices[0].message.content


# =========================================================
# 8. SOURCE CONTEXT BUILDER
# =========================================================

def build_context(matches):

    context_parts = []

    for score, filename, index, content in matches:

        page_match = re.search(
            r"\[Page\s+(\d+)\]",
            content,
            re.IGNORECASE
        )

        if page_match:
            page_info = f"Page {page_match.group(1)}"
        else:
            page_info = f"Section {index + 1}"

        context_parts.append(
            f"[Source: {filename}, {page_info}]\n{content}"
        )

    return "\n\n".join(context_parts)


# =========================================================
# 9. PROFESSIONAL DESIGN
# =========================================================

st.markdown("""
<style>

@import url(
'https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@500;600;700;800&display=swap'
);

:root {
    --ink: #182230;
    --muted: #667085;
    --line: #e7eaf0;
    --accent: #5b5bd6;
}

html, body, [class*="css"] {
    font-family: 'DM Sans', sans-serif;
}

.stApp {
    background: #f6f7fb;
    color: var(--ink);
}

.block-container {
    max-width: 1440px;
    padding-top: 2rem;
    padding-bottom: 3rem;
}

[data-testid="stSidebar"] {
    background: white;
    border-right: 1px solid var(--line);
}

.sw-brand {
    display: flex;
    align-items: center;
    gap: 11px;
    padding: 8px 4px 18px;
}

.sw-logo {
    width: 43px;
    height: 43px;
    border-radius: 13px;
    background: linear-gradient(135deg,#6565e8,#4545b8);
    display: flex;
    align-items: center;
    justify-content: center;
    color: white;
    font-size: 23px;
}

.sw-brand-name {
    font: 800 20px 'Manrope',sans-serif;
    color: #20263a;
}

.sw-brand-sub {
    font-size: 11px;
    color: #8790a2;
}

.sw-hero {
    background: linear-gradient(
        115deg,
        #22264a,
        #353b78 58%,
        #5b5bd6
    );
    color: white;
    padding: 32px;
    border-radius: 21px;
    margin-bottom: 25px;
    box-shadow: 0 12px 30px #30356b20;
}

.sw-eyebrow {
    font-size: 11px;
    letter-spacing: 1.6px;
    text-transform: uppercase;
    color: #c9ccff;
    font-weight: 700;
    margin-bottom: 10px;
}

.sw-hero h1 {
    font: 800 33px 'Manrope',sans-serif;
    color: white;
    margin: 0 0 9px;
}

.sw-hero p {
    color: #e0e2ff;
    font-size: 14px;
    margin: 0;
}

.sw-section {
    font: 700 19px 'Manrope',sans-serif;
    color: #20263a;
    margin-bottom: 5px;
}

.sw-muted {
    color: #7b8496;
    font-size: 13px;
}

.sw-card {
    background: white;
    border: 1px solid var(--line);
    border-radius: 15px;
    padding: 19px;
    box-shadow: 0 3px 12px #17203308;
}

.sw-card-label {
    color: #7b8496;
    font-size: 11px;
    letter-spacing: 1px;
    font-weight: 700;
}

.sw-card-value {
    color: #222943;
    font: 800 25px 'Manrope',sans-serif;
    margin-top: 6px;
}

.stButton > button {
    border-radius: 10px;
    font-weight: 600;
    border: 1px solid #e1e4ed;
    padding: .55rem 1rem;
}

.stButton > button[kind="primary"] {
    background: #5555cc;
    color: white;
    border-color: #5555cc;
}

.stTabs [data-baseweb="tab"] {
    font-weight: 600;
    padding: 11px 16px;
}

.stTextInput input,
.stTextArea textarea {
    border-radius: 10px !important;
}

[data-testid="stFileUploader"] {
    background: white;
    border: 1.5px dashed #c9cbea;
    border-radius: 15px;
    padding: 12px;
}

[data-testid="stChatMessage"] {
    background: white;
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 12px 15px;
    margin-bottom: 10px;
}

[data-testid="stExpander"] {
    background: white;
    border: 1px solid var(--line);
    border-radius: 12px;
}

@media(max-width:700px) {
    .block-container {
        padding: 1rem .8rem 2rem;
    }

    .sw-hero {
        padding: 23px 20px;
    }

    .sw-hero h1 {
        font-size: 25px;
    }
}

</style>
""", unsafe_allow_html=True)


# =========================================================
# 10. SESSION STATE AND DATABASE
# =========================================================

db = load_db()

if "selected_id" not in st.session_state:

    st.session_state.selected_id = (
        db["notebooks"][0]["id"]
        if db["notebooks"]
        else None
    )

if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

if "last_studio_result" not in st.session_state:
    st.session_state.last_studio_result = None


# =========================================================
# 11. SIDEBAR
# =========================================================

with st.sidebar:

    st.markdown("""
    <div class="sw-brand">
        <div class="sw-logo">✦</div>
        <div>
            <div class="sw-brand-name">SourceWise AI</div>
            <div class="sw-brand-sub">YOUR KNOWLEDGE WORKSPACE</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    st.caption("Research clearly. Learn deeply.")

    if st.button("＋ New notebook", use_container_width=True):

        st.session_state.create_notebook = True

    if st.session_state.get("create_notebook"):

        with st.form("new_notebook"):

            notebook_name = st.text_input(
                "Notebook name",
                placeholder="Cybersecurity Fundamentals"
            )

            submitted = st.form_submit_button(
                "Create notebook",
                use_container_width=True
            )

            if submitted and notebook_name.strip():

                new_notebook = {
                    "id": str(uuid.uuid4()),
                    "name": notebook_name.strip(),
                    "sources": [],
                    "notes": [],
                    "created": datetime.now().isoformat()
                }

                db["notebooks"].append(new_notebook)

                save_db(db)

                st.session_state.selected_id = new_notebook["id"]
                st.session_state.chat_history = []
                st.session_state.create_notebook = False

                st.rerun()

    st.divider()

    st.caption("YOUR NOTEBOOKS")

    for notebook in db["notebooks"]:

        label = (
            "▣ " if notebook["id"] == st.session_state.selected_id
            else "□ "
        ) + notebook["name"]

        if st.button(
            label,
            key=notebook["id"],
            use_container_width=True
        ):

            st.session_state.selected_id = notebook["id"]
            st.session_state.chat_history = []

            st.rerun()

    st.divider()

    st.caption("AI PROVIDER")

    provider = st.selectbox(
        "Provider",
        ["Gemini", "Groq"]
    )

    default_model = (
        "gemini-2.5-flash"
        if provider == "Gemini"
        else "openai/gpt-oss-120b"
    )

    model = st.text_input(
        "Model",
        value=default_model
    )

    env_key = os.getenv(
        "GEMINI_API_KEY"
        if provider == "Gemini"
        else "GROQ_API_KEY",
        ""
    )

    api_key = st.text_input(
        "API key",
        value=env_key,
        type="password"
    )

    st.caption("Keep your API key private.")


# =========================================================
# 12. MAIN DASHBOARD
# =========================================================

nb = (
    active_notebook(db, st.session_state.selected_id)
    if st.session_state.selected_id
    else None
)

st.markdown("""
<div class="sw-hero">
    <div class="sw-eyebrow">
        AI-POWERED RESEARCH WORKSPACE
    </div>
    <h1>Turn your sources into understanding.</h1>
    <p>
        Bring your documents together, ask meaningful questions,
        and create study materials grounded in your sources.
    </p>
</div>
""", unsafe_allow_html=True)


if not nb:

    st.markdown(
        '<div class="sw-section">Start with a notebook</div>'
        '<div class="sw-muted">Create a notebook using the sidebar.</div>',
        unsafe_allow_html=True
    )

    c1, c2, c3 = st.columns(3)

    cards = [
        ("01", "Add your sources", "Upload PDFs, Word files and notes."),
        ("02", "Ask with context", "Get AI answers based on your documents."),
        ("03", "Create study tools", "Generate summaries, quizzes and flashcards.")
    ]

    for col, item in zip([c1, c2, c3], cards):

        with col:

            st.markdown(
                f"""
                <div class="sw-card">
                    <div class="sw-card-label">STEP {item[0]}</div>
                    <h3>{item[1]}</h3>
                    <div class="sw-muted">{item[2]}</div>
                </div>
                """,
                unsafe_allow_html=True
            )

    st.stop()


# =========================================================
# 13. NOTEBOOK HEADER
# =========================================================

top1, top2 = st.columns([3, 1])

with top1:

    st.markdown(
        f"""
        <div class="sw-section">{nb["name"]}</div>
        <div class="sw-muted">
            Your personal research and learning workspace.
        </div>
        """,
        unsafe_allow_html=True
    )

with top2:

    if st.button("Delete notebook"):

        db["notebooks"] = [
            x for x in db["notebooks"]
            if x["id"] != nb["id"]
        ]

        save_db(db)

        st.session_state.selected_id = (
            db["notebooks"][0]["id"]
            if db["notebooks"]
            else None
        )

        st.session_state.chat_history = []

        st.rerun()


# =========================================================
# 14. NOTEBOOK STATISTICS
# =========================================================

m1, m2, m3 = st.columns(3)

statistics = [
    (m1, "SOURCES", len(nb["sources"])),
    (m2, "SAVED NOTES", len(nb["notes"])),
    (m3, "WORKSPACE STATUS", "Ready")
]

for col, label, value in statistics:

    with col:

        st.markdown(
            f"""
            <div class="sw-card">
                <div class="sw-card-label">{label}</div>
                <div class="sw-card-value">{value}</div>
            </div>
            """,
            unsafe_allow_html=True
        )


st.write("")

tabs = st.tabs([
    "Chat",
    "Sources",
    "Studio",
    "Notes"
])


# =========================================================
# 15. SOURCES TAB
# =========================================================

with tabs[1]:

    st.markdown(
        '<div class="sw-section">Your sources</div>'
        '<div class="sw-muted">Upload your reference documents.</div>',
        unsafe_allow_html=True
    )

    files = st.file_uploader(
        "Upload PDF, DOCX, TXT or Markdown",
        type=["pdf", "docx", "txt", "md"],
        accept_multiple_files=True
    )

    ocr_choice = st.selectbox(
        "OCR language",
        options=[
            "English (faster)",
            "English + Urdu + Arabic"
        ]
    )
    ocr_language = (
        "eng"
        if ocr_choice == "English (faster)"
        else "eng+urd+ara"
    )

    st.caption(
        "Choose English for faster processing when your PDF is an English textbook. "
        "Choose the combined option if the scanned pages contain Urdu or Arabic."
    )

    if st.button(
        "Add selected sources",
        disabled=not files,
        type="primary"
    ):

        added = 0
        skipped = 0

        for file in files:

            if any(
                source["name"] == file.name
                for source in nb["sources"]
            ):
                st.warning(f"{file.name} is already uploaded.")
                skipped += 1
                continue

            progress_bar = st.progress(0)
            progress_status = st.empty()

            try:

                if file.name.lower().endswith(".pdf"):
                    progress_status.info(
                        f"Preparing {file.name} for page-by-page processing..."
                    )

                    def update_pdf_progress(page_number, total_pages, used_ocr):
                        progress_bar.progress(
                            page_number / total_pages
                        )
                        task = "OCR recognition" if used_ocr else "Text extraction"
                        progress_status.info(
                            f"{file.name}: page {page_number} of {total_pages} "
                            f"· {task}"
                        )

                    content = extract_text(
                        file,
                        ocr_language=ocr_language,
                        progress_callback=update_pdf_progress
                    )
                else:
                    progress_status.info(f"Reading {file.name}...")
                    content = extract_text(file)
                    progress_bar.progress(1.0)

                if not content.strip():
                    progress_status.warning(
                        f"No readable text found in {file.name}."
                    )
                    skipped += 1
                    continue

                source = {
                    "id": str(uuid.uuid4()),
                    "name": file.name,
                    "text": content,
                    "chunks": chunks(content),
                    "added": datetime.now().isoformat()
                }

                nb["sources"].append(source)
                added += 1
                progress_status.success(
                    f"Finished {file.name}. Extracted text from the document."
                )

            except Exception as error:
                progress_status.error(
                    f"Could not read {file.name}: {error}"
                )

        save_db(db)

        if added:
            st.success(f"Added {added} source(s).")
        if skipped:
            st.info(f"Skipped {skipped} file(s).")

        if added:
            st.rerun()

    st.divider()

    if not nb["sources"]:
        st.info("Your source list is empty.")

    for source in nb["sources"]:

        with st.expander(
            f"📄 {source['name']} · {len(source.get('chunks', []))} sections"
        ):

            text_preview = source.get("text", "")

            st.write(
                text_preview[:4000]
                + ("…" if len(text_preview) > 4000 else "")
            )

            units = detect_units(text_preview)

            if units:
                st.markdown("**Detected units and chapters:**")
                for unit in units:
                    st.write(f"• {unit['heading']}")

            if st.button(
                "Remove source",
                key="remove_" + source["id"]
            ):
                nb["sources"] = [
                    s for s in nb["sources"]
                    if s["id"] != source["id"]
                ]
                save_db(db)
                st.rerun()


# =========================================================
# 16. CHAT TAB
# =========================================================

with tabs[0]:

    st.markdown(
        '<div class="sw-section">Ask your sources</div>'
        '<div class="sw-muted">Ask questions about your uploaded documents.</div>',
        unsafe_allow_html=True
    )

    for message in st.session_state.chat_history:

        with st.chat_message(message["role"]):

            st.markdown(message["content"])

    question = st.chat_input(
        "Ask a question about your uploaded sources...",
        disabled=not nb["sources"]
    )

    if not nb["sources"]:

        st.info(
            "Upload a document in the Sources tab to start chatting."
        )

    if question:

        if not api_key:

            st.error(
                f"Please add your {provider} API key in the sidebar."
            )

        else:

            st.session_state.chat_history.append({
                "role": "user",
                "content": question
            })

            with st.chat_message("user"):

                st.markdown(question)

            matches = retrieve(
                nb["sources"],
                question,
                limit=12
            )

            context = build_context(matches)

            if not context:

                context = (
                    "No relevant document sections were found. "
                    "Explain that the search could not locate enough "
                    "evidence to answer the question."
                )

            prompt = f"""
You are SourceWise AI, a careful document research assistant.

IMPORTANT RULES:

1. Answer using the supplied document excerpts.
2. Do not invent facts or pretend to have read missing pages.
3. If the information is missing, explain that clearly.
4. Explain difficult concepts in simple language when requested.
5. For summaries, organize the answer with useful headings.
6. Cite important claims using the provided source references.
7. If the user asks about a unit or chapter, focus on that unit.
8. Do not confuse different units or chapters.

SOURCE EXCERPTS:

{context}

QUESTION:

{question}

Write a helpful, accurate answer.
"""

            with st.chat_message("assistant"):

                with st.spinner(
                    "Searching your documents and preparing an answer..."
                ):

                    try:

                        answer = call_ai(
                            prompt,
                            provider,
                            model,
                            api_key
                        )

                        st.markdown(answer)

                        st.session_state.chat_history.append({
                            "role": "assistant",
                            "content": answer
                        })

                    except Exception as error:

                        st.error(
                            f"AI request failed: {error}"
                        )

                        st.caption(
                            "Check your API key, model name and connection."
                        )


# =========================================================
# 17. STUDIO TAB
# =========================================================

with tabs[2]:

    st.markdown(
        '<div class="sw-section">Studio</div>'
        '<div class="sw-muted">Turn your documents into useful study materials.</div>',
        unsafe_allow_html=True
    )

    if not nb["sources"]:

        st.info("Upload documents before using Studio.")

    else:

        tool = st.selectbox(
            "Choose an output",
            [
                "Study guide",
                "Short summary",
                "Unit summary",
                "Practice quiz",
                "Flashcards",
                "Key concepts"
            ]
        )

        focus = st.text_input(
            "Unit, chapter or topic",
            placeholder="Example: Unit 10"
        )

        if st.button(
            "Generate learning material",
            type="primary"
        ):

            if not api_key:

                st.error(
                    f"Add your {provider} API key in the sidebar."
                )

            else:

                if tool == "Unit summary" and not focus.strip():

                    st.warning(
                        "Enter a unit or chapter number first."
                    )

                else:

                    search_query = (
                        focus.strip()
                        if focus.strip()
                        else "important concepts and main ideas"
                    )

                    matches = retrieve(
                        nb["sources"],
                        search_query,
                        limit=20
                    )

                    # If no focused matches are found,
                    # use a limited amount of general source content.

                    if not matches:

                        for source in nb["sources"]:

                            for i, chunk in enumerate(
                                source.get("chunks", [])[:5]
                            ):

                                matches.append((
                                    1,
                                    source["name"],
                                    i,
                                    chunk
                                ))

                    context = build_context(matches)

                    instructions = {

                        "Study guide":
                        """
                        Create a detailed study guide with headings,
                        simple explanations, key terms, examples
                        and revision points.
                        """,

                        "Short summary":
                        """
                        Create a concise summary containing the
                        most important information.
                        """,

                        "Unit summary":
                        """
                        Create a complete summary of the requested
                        unit or chapter. Include its main headings,
                        definitions, important concepts and examples.
                        Do not include unrelated units.
                        """,

                        "Practice quiz":
                        """
                        Create 10 practice questions of mixed difficulty.
                        Include four options for MCQs and an answer key
                        with brief explanations.
                        """,

                        "Flashcards":
                        """
                        Create 12 question-and-answer flashcards.
                        Keep answers concise and accurate.
                        """,

                        "Key concepts":
                        """
                        Identify and explain the important concepts,
                        definitions and relationships in the sources.
                        """
                    }

                    prompt = f"""
You are an educational research assistant.

Use only the supplied source material.

If information is missing, say so.
Do not invent definitions, facts or examples.
Use simple English.
Keep the requested unit separate from other units.
Include source filenames and page references where available.

TASK:
{instructions[tool]}

REQUESTED FOCUS:
{focus if focus.strip() else "The supplied material"}

SOURCE MATERIAL:

{context}
"""

                    with st.spinner(
                        "Creating your learning material..."
                    ):

                        try:

                            result = call_ai(
                                prompt,
                                provider,
                                model,
                                api_key
                            )

                            st.session_state.last_studio_result = {
                                "title": tool + " - " + (
                                    focus or "All sources"
                                ),
                                "content": result
                            }

                        except Exception as error:

                            st.error(
                                f"Generation failed: {error}"
                            )

        if st.session_state.last_studio_result:

            st.divider()

            st.markdown("### Generated material")

            st.markdown(
                st.session_state.last_studio_result["content"]
            )

            if st.button(
                "Save this output as a note",
                key="save_studio_output"
            ):

                nb["notes"].append({

                    "id": str(uuid.uuid4()),

                    "title":
                    st.session_state.last_studio_result["title"],

                    "content":
                    st.session_state.last_studio_result["content"],

                    "created": datetime.now().isoformat()
                })

                save_db(db)

                st.success("Saved to your Notes tab.")


# =========================================================
# 18. NOTES TAB
# =========================================================

with tabs[3]:

    st.markdown(
        '<div class="sw-section">Notebook notes</div>'
        '<div class="sw-muted">Save your ideas and useful AI outputs.</div>',
        unsafe_allow_html=True
    )

    with st.form("add_note"):

        note_title = st.text_input(
            "Note title",
            placeholder="My study notes"
        )

        note_body = st.text_area(
            "Write your note",
            height=120
        )

        save_note = st.form_submit_button(
            "Save note"
        )

        if save_note and note_body.strip():

            nb["notes"].append({

                "id": str(uuid.uuid4()),

                "title": note_title.strip() or "Untitled note",

                "content": note_body.strip(),

                "created": datetime.now().isoformat()
            })

            save_db(db)

            st.success("Note saved.")

            st.rerun()

    st.divider()

    if not nb["notes"]:

        st.info("No notes saved yet.")

    for note in reversed(nb["notes"]):

        with st.expander(note["title"]):

            st.write(note["content"])

            if st.button(
                "Delete note",
                key="delete_" + note["id"]
            ):

                nb["notes"] = [
                    n for n in nb["notes"]
                    if n["id"] != note["id"]
                ]

                save_db(db)

                st.rerun()


# =========================================================
# 19. FOOTER
# =========================================================

st.divider()

st.caption(
    "SourceWise AI | An independent AI-powered learning workspace. "
    "Inspired by source-grounded notebook tools."
)
