SourceWise AI — NotebookLM-inspired app
A local Streamlit research and study assistant. Upload PDF, DOCX, TXT or Markdown sources, ask questions grounded in retrieved excerpts, generate study guides/quizzes/flashcards, and save notes.
1. Requirements
Python 3.10 or newer
Internet connection for Gemini or Groq API calls
A Gemini API key OR Groq API key
2. Install on Windows
Open Command Prompt in this project folder:
```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```
3. Add an API key
Option A: Enter your key in the app's sidebar each time.
Option B: Copy `.env.example` to `.env` and add your key:
```env
GEMINI_API_KEY=your_gemini_key_here
GROQ_API_KEY=your_groq_key_here
```
Never upload `.env` to GitHub or share your API key.
4. Run
```bat
streamlit run app.py
```
The app opens in your browser, usually at `http://localhost:8501`.
Included
Multiple notebooks
PDF, DOCX, TXT and Markdown upload
Source preview and removal
Source-grounded chat with filename/section citations
Study guide, summary, quiz, flashcards and key-concept generation
Notes saved locally in `workspace/notebooks.json`
Gemini and Groq provider selection
Important limitations of this first version
Retrieval uses lightweight keyword matching, not embeddings/vector search.
PDF extraction works best on text-based PDFs; scanned PDFs need OCR.
Generated answers depend on the selected model and retrieved excerpts.
Data is stored locally without user accounts or encryption. Do not use it for confidential documents.
It does not yet generate audio/podcast files, mind maps, or share notebooks.
Suggested next upgrades
Embedding-based retrieval with FAISS or Chroma.
OCR for scanned PDFs.
Audio overview generation.
Visual mind maps and source-to-source connections.
Authentication, cloud database and deployment.
