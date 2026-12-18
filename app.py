"""
QuizQuest: turn your own notes into a quiz GAME
------------------------------------------------
Paste notes (or upload a PDF) -> play a one-question-at-a-time quiz with XP, streaks,
lives and a 50/50 lifeline -> get a rank, a "revise these topics" list and a leaderboard.

Code map (so every teammate knows where their part is):
  PART A - Question engine : read_pdf, call_gemini, parse_json, clean_questions, offline_questions
  PART B - Game logic      : new_state, answer, use_fifty, next_q (XP, streaks, lives, lifeline, leaderboard)
  PART C - Look & feel     : CSS, HTML builders (hud_html, qcard_html, result_html), the Gradio layout

Run:  pip install -r requirements.txt  &&  python app.py
Free Gemini key (optional, for smarter AI questions): https://aistudio.google.com/apikey
"""

import html
import json
import os
import random
import re
import sys
from collections import Counter

import gradio as gr
import requests

MAX_Q = 20
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")  # change if Google renames it
LEADERBOARD = []  # (name, xp, percent) - lives in memory only (no database), resets on restart

SAMPLE = (
    "Encapsulation is the bundling of data and the methods that operate on that data into a single unit called a class. "
    "Access specifiers such as private, protected and public control which parts of a class can be accessed from outside.\n"
    "Inheritance allows a derived class to acquire the properties and behaviors of a base class. "
    "It promotes code reuse and models an is-a relationship between classes.\n"
    "Polymorphism means one interface with many forms. Compile-time polymorphism is achieved with function overloading "
    "and operator overloading, while runtime polymorphism is achieved with virtual functions and base-class pointers.\n"
    "Abstraction hides complex implementation details and exposes only the essential features. "
    "In C++ it is implemented using abstract classes that contain at least one pure virtual function.\n"
    "A constructor is a special member function that is automatically called when an object of a class is created. "
    "It has the same name as the class and no return type.\n"
    "A destructor is called automatically when an object goes out of scope or is deleted. "
    "It is named with a tilde before the class name and is used to release resources such as dynamically allocated memory."
)


# =============================================================================
# PART A - QUESTION ENGINE  (notes -> list of MCQs)
# =============================================================================
def read_pdf(file) -> str:
    """Extract text from an uploaded PDF (pypdf = a small library that reads PDFs)."""
    if not file:
        return ""
    from pypdf import PdfReader

    path = file if isinstance(file, str) else getattr(file, "name", None)
    return "\n".join((p.extract_text() or "") for p in PdfReader(path).pages)


PROMPT = """You are an expert teacher writing a revision test.
From the NOTES below, write exactly {n} multiple-choice questions at {difficulty} difficulty.

Rules:
- Use ONLY facts found in the notes. Do not invent information.
- Each question has exactly 4 options (plain text, no "A)" or "1." prefixes) and exactly one correct option.
- Give a one-line explanation of why the answer is correct.
- Give a short topic tag (2-4 words) for each question, taken from the notes.
- Return ONLY a JSON array, no other text, in this format:
[{{"question": "...", "options": ["...", "...", "...", "..."], "answer_index": 0,
   "explanation": "...", "topic": "..."}}]

NOTES:
\"\"\"
{notes}
\"\"\"
"""


def call_gemini(notes: str, n: int, difficulty: str, key: str) -> list:
    """Ask Gemini (free tier) for MCQs as JSON, using plain HTTP (no extra SDK needed)."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    body = {
        "contents": [{"parts": [{"text": PROMPT.format(n=n, difficulty=difficulty, notes=notes[:12000])}]}],
        "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"},
    }
    r = requests.post(url, params={"key": key}, json=body, timeout=90)
    r.raise_for_status()
    return parse_json(r.json()["candidates"][0]["content"]["parts"][0]["text"])


def parse_json(raw: str) -> list:
    """LLMs sometimes wrap JSON in ```fences```; strip them and parse safely."""
    raw = re.sub(r"```(?:json)?", "", raw).strip()
    start, end = raw.find("["), raw.rfind("]")
    data = json.loads(raw[start : end + 1] if start != -1 else raw)
    if isinstance(data, dict):
        data = data.get("questions", [])
    return data


def clean_questions(items: list, n: int) -> list:
    """Validate every question (4 distinct options, valid answer) and shuffle the options."""
    good = []
    for it in items:
        try:
            opts = [str(o).strip() for o in it["options"]]
            idx = int(it["answer_index"])
            if len(opts) != 4 or not 0 <= idx < 4 or len(set(opts)) < 4:
                continue
            correct = opts[idx]
            random.shuffle(opts)  # LLMs love putting the answer first, so we shuffle
            good.append(
                {
                    "question": str(it["question"]).strip(),
                    "options": opts,
                    "answer": correct,
                    "explanation": str(it.get("explanation", "")).strip(),
                    "topic": str(it.get("topic", "General")).strip() or "General",
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return good[:n]


STOP = set(
    "the and for with that this from they their there which when where while what who how not but are was were "
    "been being have has had will would should could does did can may also such these those into than then its "
    "your you our out over under about more most some any each other because between during after before using used "
    "use called known based often usually generally mainly".split()
)


def offline_questions(notes: str, n: int) -> list:
    """No-AI fallback: blank out a key term in a sentence and use other key terms as wrong options."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", notes) if 40 <= len(s.strip()) <= 300]
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{4,}", notes) if w.lower() not in STOP]
    freq = Counter(w.lower() for w in words)
    pool = [w for w, _ in freq.most_common(80)]
    if len(pool) < 6:
        return []
    random.shuffle(sentences)
    out = []
    for s in sentences:
        cands = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{4,}", s) if w.lower() in freq and w.lower() not in STOP]
        if not cands:
            continue
        ans = max(cands, key=lambda w: (freq[w.lower()], len(w)))
        in_sentence = {w.lower() for w in re.findall(r"[A-Za-z\-]+", s)}
        distract = [w for w in pool if w != ans.lower() and w not in in_sentence]
        if len(distract) < 3:
            continue
        opts = [ans] + random.sample(distract, 3)
        random.shuffle(opts)
        out.append(
            {
                "question": "Fill in the blank: " + re.sub(re.escape(ans), "_____", s, count=1, flags=re.I),
                "options": opts,
                "answer": ans,
                "explanation": f'From your notes: "{s}"',
                "topic": ans.capitalize(),
            }
        )
        if len(out) >= n:
            break
    return out


# =============================================================================
# PART B - GAME LOGIC  (XP, streaks, lives, 50/50, leaderboard)
# The whole game lives in one dictionary called the "state".
# =============================================================================
def new_state(qs, name, survival):
    return {
        "phase": "question",  # question -> feedback -> (next question) ... -> result
        "qs": qs, "i": 0, "score": 0, "xp": 0, "streak": 0, "best": 0,
        "lives": 3, "survival": bool(survival), "over": False,
        "fifty": 1, "hidden": [], "picked": None, "fb": "",
        "weak": {}, "log": [], "name": (name or "Player").strip()[:20] or "Player", "saved": False,
    }


def answer(s, k):
    """Player clicked answer button k."""
    if not s or s["phase"] != "question":
        return view(s)
    q = s["qs"][s["i"]]
    chosen = q["options"][k]
    ok = chosen == q["answer"]
    if ok:
        s["streak"] += 1
        s["best"] = max(s["best"], s["streak"])
        gained = 100 + 25 * min(s["streak"] - 1, 4)  # streak bonus, capped
        s["xp"] += gained
        s["score"] += 1
        fire = f" · 🔥 {s['streak']} in a row!" if s["streak"] >= 2 else ""
        s["fb"] = (f'<div class="fb good">✅ <b>Correct!</b> +{gained} XP{fire}'
                   f'<div class="why">{html.escape(q["explanation"])}</div></div>')
    else:
        s["streak"] = 0
        s["weak"][q["topic"]] = s["weak"].get(q["topic"], 0) + 1
        if s["survival"]:
            s["lives"] -= 1
            s["over"] = s["lives"] <= 0
        s["fb"] = (f'<div class="fb bad">❌ <b>Not quite.</b> The answer is <b>{html.escape(q["answer"])}</b>'
                   f'<div class="why">{html.escape(q["explanation"])}</div></div>')
    s["log"].append({"q": q["question"], "chosen": chosen, "answer": q["answer"], "ok": ok, "topic": q["topic"]})
    s["picked"], s["phase"] = k, "feedback"
    return view(s)


def use_fifty(s):
    """50/50 lifeline: hide two wrong options (once per game)."""
    if s and s["phase"] == "question" and s["fifty"] > 0:
        q = s["qs"][s["i"]]
        wrong = [k for k, o in enumerate(q["options"]) if o != q["answer"]]
        s["hidden"] = random.sample(wrong, 2)
        s["fifty"] -= 1
    return view(s)


def next_q(s):
    """Move to the next question, or finish the game."""
    if not s or s["phase"] != "feedback":
        return view(s)
    if s["over"] or s["i"] + 1 >= len(s["qs"]):
        s["phase"] = "result"
        if not s["saved"]:
            pct = round(100 * s["score"] / max(1, len(s["log"])))
            LEADERBOARD.append((s["name"], s["xp"], pct))
            LEADERBOARD.sort(key=lambda r: -r[1])
            del LEADERBOARD[8:]
            s["saved"] = True
    else:
        s["i"] += 1
        s["phase"], s["hidden"], s["picked"], s["fb"] = "question", [], None, ""
    return view(s)


def rank_of(pct):
    if pct >= 90: return "🏆 Quiz Legend", 3
    if pct >= 70: return "⭐ Brain Master", 3 if pct >= 85 else 2
    if pct >= 50: return "🚀 Rising Learner", 2
    return "🌱 Keep Growing", 1


# =============================================================================
# PART C - LOOK & FEEL  (CSS + HTML pieces)
# =============================================================================
CSS = """
.gradio-container{
 --body-background-fill:#0d0b24; --background-fill-primary:#181540; --background-fill-secondary:#120f33;
 --block-background-fill:#181540; --body-text-color:#eeedff; --body-text-color-subdued:#a9a5e8;
 --block-label-text-color:#b9b5ff; --block-title-text-color:#b9b5ff; --input-background-fill:#241f5c;
 --border-color-primary:#3a3392; --block-border-color:#3a3392; --input-border-color:#3a3392;
 --button-secondary-background-fill:#241f5c; --button-secondary-text-color:#eeedff; --button-secondary-border-color:#4a43b5;
 background:radial-gradient(circle at 20% 0%,#2b1b6b 0%,#0d0b24 55%) !important;
 max-width:980px !important; margin:auto !important;
}
.hero{text-align:center;padding:18px 8px 4px}
.hero h1{font-size:2.6rem;margin:0;font-weight:900;background:linear-gradient(90deg,#ffd166,#ff6b9d,#7c5cff);
 -webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent}
.hero p{color:#b9b5ff;margin:6px 0 0;font-size:1.05rem}
.hud{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;margin-top:6px}
.chip{background:#241f5c;border:1px solid #4a43b5;border-radius:999px;padding:6px 14px;font-weight:700;color:#eeedff}
.bar{height:10px;background:#241f5c;border-radius:99px;overflow:hidden;margin:12px 4px 0}
.bar>div{height:100%;background:linear-gradient(90deg,#7c5cff,#ff6b9d,#ffd166);transition:width .4s}
.qcard{background:linear-gradient(135deg,#2a2370,#4b2a8f);border-radius:20px;padding:22px;margin:12px 0;
 box-shadow:0 10px 30px #0006;animation:pop .35s}
.qmeta{display:flex;justify-content:space-between;color:#cfc9ff;font-weight:700;font-size:.9rem;margin-bottom:10px}
.qtext{font-size:1.35rem;font-weight:800;line-height:1.5;color:#fff}
.ans-btn{font-size:1.05rem !important;padding:18px 14px !important;border-radius:16px !important;min-height:72px;
 text-align:left !important;transition:transform .12s,box-shadow .12s}
.ans-btn:hover{transform:translateY(-3px);box-shadow:0 8px 20px #0008}
.ans-btn.primary{background:linear-gradient(90deg,#10b981,#34d399) !important;color:#04251a !important;border:none !important}
.ans-btn.stop{background:linear-gradient(90deg,#ef4444,#f97316) !important;color:#fff !important;border:none !important}
.fb{border-radius:16px;padding:14px 18px;margin-top:10px;font-size:1.05rem;animation:pop .3s}
.fb.good{background:#0f3d2e;border:1px solid #34d399;color:#d1fae5}
.fb.bad{background:#4a1626;border:1px solid #f87171;color:#fee2e2;animation:shake .4s}
.why{margin-top:6px;font-size:.95rem;opacity:.9}
.big{text-align:center;padding:26px;border-radius:24px;background:linear-gradient(135deg,#2a2370,#4b2a8f);
 box-shadow:0 10px 30px #0006;animation:pop .5s}
.big .rank{font-size:2rem;font-weight:900;color:#ffd166}
.big .stars{font-size:2.4rem;letter-spacing:6px;margin:6px 0}
.big .score{font-size:3rem;font-weight:900;color:#fff}
.stats{display:flex;flex-wrap:wrap;gap:10px;justify-content:center;margin-top:10px}
.panel{background:#181540;border:1px solid #3a3392;border-radius:18px;padding:16px 20px;margin-top:14px;color:#eeedff}
.panel h3{margin:0 0 8px;color:#ffd166}
.rev{padding:8px 0;border-bottom:1px solid #2c2770;font-size:.95rem}
.rev:last-child{border-bottom:none}
.confetti{position:fixed;inset:0;pointer-events:none;overflow:hidden;z-index:50}
.confetti span{position:absolute;top:-40px;font-size:26px;animation:fall 3.6s linear forwards}
@keyframes fall{to{transform:translateY(110vh) rotate(360deg)}}
@keyframes pop{from{transform:scale(.95);opacity:0}to{transform:scale(1);opacity:1}}
@keyframes shake{0%,100%{transform:translateX(0)}25%{transform:translateX(-6px)}75%{transform:translateX(6px)}}
"""

HERO = ('<div class="hero"><h1>🎮 QuizQuest</h1>'
        '<p>Turn your own notes into a game. Earn XP, build streaks, beat the leaderboard.</p></div>')


def hud_html(s):
    n = len(s["qs"])
    hearts = ("❤️" * s["lives"] + "🖤" * (3 - s["lives"])) if s["survival"] else "♾️ Practice mode"
    pct = int(100 * s["i"] / n)
    return (f'<div class="hud"><span class="chip">👤 {html.escape(s["name"])}</span>'
            f'<span class="chip">⚡ {s["xp"]} XP</span><span class="chip">🔥 Streak {s["streak"]}</span>'
            f'<span class="chip">{hearts}</span></div><div class="bar"><div style="width:{pct}%"></div></div>')


def qcard_html(s):
    q = s["qs"][s["i"]]
    return (f'<div class="qcard"><div class="qmeta"><span>Question {s["i"] + 1} / {len(s["qs"])}</span>'
            f'<span>🏷️ {html.escape(q["topic"])}</span></div><div class="qtext">{html.escape(q["question"])}</div></div>')


def confetti_html():
    bits = "".join(
        f'<span style="left:{random.randint(0, 96)}%;animation-delay:{random.random() * 2:.2f}s">{random.choice("🎉✨🎊⭐")}</span>'
        for _ in range(26))
    return f'<div class="confetti">{bits}</div>'


def result_html(s):
    n = max(1, len(s["log"]))
    pct = round(100 * s["score"] / n)
    rank, stars = rank_of(pct)
    title = "💀 Game over!" if s["over"] else "🏁 Quest complete!"
    weak = "".join(f"<div>📚 <b>{html.escape(t)}</b> ({c} missed)</div>"
                   for t, c in sorted(s["weak"].items(), key=lambda kv: -kv[1]))
    weak = weak or "<div>🏆 Flawless! Nothing to revise.</div>"
    board = "".join(
        f'<div class="rev">{"🥇🥈🥉"[i] if i < 3 else "▫️"} <b>{html.escape(nm)}</b> · {xp} XP · {p}%</div>'
        for i, (nm, xp, p) in enumerate(LEADERBOARD[:5]))
    review = "".join(
        f'<div class="rev">{"✅" if r["ok"] else "❌"} <b>Q{i + 1}.</b> {html.escape(r["q"])}<br>'
        f'<small>You: {html.escape(r["chosen"])} · Answer: <b>{html.escape(r["answer"])}</b></small></div>'
        for i, r in enumerate(s["log"]))
    return (
        (confetti_html() if pct >= 70 else "") +
        f'<div class="big"><div>{title}</div><div class="rank">{rank}</div>'
        f'<div class="stars">{"⭐" * stars}{"☆" * (3 - stars)}</div>'
        f'<div class="score">{s["score"]} / {len(s["log"])}</div>'
        f'<div class="stats"><span class="chip">⚡ {s["xp"]} XP</span><span class="chip">🎯 {pct}% accuracy</span>'
        f'<span class="chip">🔥 Best streak {s["best"]}</span></div></div>'
        f'<div class="panel"><h3>📚 Revise these topics</h3>{weak}</div>'
        f'<div class="panel"><h3>🏅 Leaderboard (this session)</h3>{board}</div>'
        f'<div class="panel"><details><summary><b>See all answers</b></summary>{review}</details></div>'
    )


def view(s, status=""):
    """Turn the game state into the list of things the screen must show.
    Order must match OUTPUTS below."""
    hide = gr.update(visible=False)
    show = gr.update(visible=True)
    if s is None or s["phase"] == "setup":
        return [None, status, show, hide, hide, "", "", hide, hide, hide, hide, hide, "", hide, ""]
    if s["phase"] == "result":
        return [s, status, hide, hide, show, "", "", hide, hide, hide, hide, hide, "", hide, result_html(s)]
    q = s["qs"][s["i"]]
    btns = []
    for k, opt in enumerate(q["options"]):
        label = f"{'ABCD'[k]}.  {opt}"
        vis = k not in s["hidden"]
        if s["phase"] == "question":
            btns.append(gr.update(value=label, visible=vis, interactive=True, variant="secondary"))
        else:
            variant = "primary" if opt == q["answer"] else ("stop" if k == s["picked"] else "secondary")
            btns.append(gr.update(value=label, visible=vis, interactive=False, variant=variant))
    in_q = s["phase"] == "question"
    last = s["over"] or s["i"] + 1 >= len(s["qs"])
    return [
        s, status, hide, show, hide, hud_html(s), qcard_html(s), *btns,
        gr.update(visible=in_q and s["fifty"] > 0, value=f"🎯 50/50 lifeline ({s['fifty']} left)"),
        s["fb"] if not in_q else "",
        gr.update(visible=not in_q, value="See results 🏁" if last else "Next question ➡️"),
        "",
    ]


def start(text, pdf, n, difficulty, key, name, survival):
    """Build the questions, then start the game."""
    source = (text or "").strip()
    if pdf:
        try:
            source += "\n" + read_pdf(pdf)
        except Exception as e:
            return view(None, f"⚠️ Could not read the PDF ({type(e).__name__}). Paste text instead.")
    if len(source) < 200:
        return view(None, "⚠️ Please paste at least a paragraph or two of notes (200+ characters).")
    n, key, note, qs = int(n), (key or "").strip(), "", []
    if key:
        try:
            qs = clean_questions(call_gemini(source, n, difficulty, key), n)
        except Exception as e:
            note = f"AI call failed ({type(e).__name__}), so offline mode was used."
    if not qs:
        qs = offline_questions(source, n)
    if not qs:
        return view(None, "⚠️ Could not make questions from this text. Try longer, sentence-style notes.")
    return view(new_state(qs, name, survival), note)


def play_again():
    return view(None)


# =============================================================================
# THE WEB PAGE
# =============================================================================
with gr.Blocks(title="QuizQuest") as demo:
    gr.HTML(f"<style>{CSS}</style>")
    gr.HTML(HERO)
    state = gr.State(None)
    status = gr.Markdown()

    # --- Screen 1: setup ---
    with gr.Column(visible=True) as setup_col:
        with gr.Row():
            with gr.Column(scale=3):
                text = gr.Textbox(label="📝 Paste your notes", lines=11, placeholder="Paste a unit / chapter here...")
                with gr.Row():
                    sample_btn = gr.Button("✨ Load sample notes")
                    pdf = gr.File(label="…or upload a PDF", file_types=[".pdf"], type="filepath")
            with gr.Column(scale=2):
                name = gr.Textbox(label="👤 Player name", value="Player 1")
                n = gr.Slider(3, MAX_Q, value=8, step=1, label="Number of questions")
                difficulty = gr.Dropdown(["Easy", "Medium", "Hard"], value="Medium", label="Difficulty (AI mode)")
                survival = gr.Checkbox(label="💀 Survival mode (3 lives)", value=False)
                key = gr.Textbox(label="🔑 Gemini API key (free, optional)", type="password",
                                 value=os.getenv("GEMINI_API_KEY", ""),
                                 info="aistudio.google.com/apikey. Leave blank for offline mode.")
                start_btn = gr.Button("🚀 Start Quest", variant="primary", size="lg")

    # --- Screen 2: the game ---
    with gr.Column(visible=False) as game_col:
        hud = gr.HTML()
        qcard = gr.HTML()
        with gr.Row():
            b0 = gr.Button(elem_classes=["ans-btn"])
            b1 = gr.Button(elem_classes=["ans-btn"])
        with gr.Row():
            b2 = gr.Button(elem_classes=["ans-btn"])
            b3 = gr.Button(elem_classes=["ans-btn"])
        fifty_btn = gr.Button("🎯 50/50 lifeline (1 left)")
        fb = gr.HTML()
        next_btn = gr.Button("Next question ➡️", variant="primary", size="lg", visible=False)

    # --- Screen 3: results ---
    with gr.Column(visible=False) as result_col:
        result = gr.HTML()
        again_btn = gr.Button("🔄 Play again with new notes", variant="primary", size="lg")

    OUTPUTS = [state, status, setup_col, game_col, result_col, hud, qcard, b0, b1, b2, b3,
               fifty_btn, fb, next_btn, result]

    def make_answer(k):
        return lambda s: answer(s, k)

    sample_btn.click(lambda: SAMPLE, None, text)
    start_btn.click(start, [text, pdf, n, difficulty, key, name, survival], OUTPUTS)
    for k, b in enumerate([b0, b1, b2, b3]):
        b.click(make_answer(k), [state], OUTPUTS)
    fifty_btn.click(use_fifty, [state], OUTPUTS)
    next_btn.click(next_q, [state], OUTPUTS)
    again_btn.click(play_again, None, OUTPUTS)


def main():
    # Public link is needed in Colab (a plain local link is not reachable there).
    # "!python app.py" runs as a separate program, so we check Colab's environment variables too.
    share = bool("google.colab" in sys.modules or os.getenv("COLAB_RELEASE_TAG") or os.getenv("COLAB_GPU")
                 or os.path.exists("/content") or os.getenv("SHARE"))
    try:
        demo.launch(share=share, css=CSS)  # newer Gradio takes css here
    except TypeError:
        demo.launch(share=share)  # older Gradio: css already injected via <style>


if __name__ == "__main__":
    main()
