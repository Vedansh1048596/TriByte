# 🎮 QuizQuest — Notes-to-Quiz AI Revision Game

Turn your own notes (pasted text or PDF) into a quiz **game**: one question at a time, XP, streaks,
a 50/50 lifeline, an optional survival mode, a rank + stars at the end, a **"revise these topics"** list
built from your wrong answers, and a session leaderboard.

Built for SIH26101 (AI learning platform that generates MCQs from learning materials), Problem 3.

## Problem
Students revise by re-reading, which is the weakest way to learn, and practice questions for their exact syllabus rarely exist.
Faculty have no time to write fresh MCQs for every unit.

## Features
- Paste notes or upload a PDF; choose difficulty and number of questions (3-20)
- LLM generates MCQs as structured **JSON** (4 options, answer, one-line explanation, topic tag)
- Game mechanics: XP, streak bonus, 50/50 lifeline, survival mode (3 lives), ranks and stars, confetti
- Instant feedback with an explanation after every answer
- **Weak-topic report** from wrong answers, full answer review, and a session leaderboard
- **Offline fallback**: works with no API key (fill-in-the-blank MCQs from your own sentences)
- Free tools only, no login, no database

## Tech stack
Python · Gradio (UI) · Google Gemini free tier (LLM, plain HTTP) · pypdf (PDF reading)

## Run on a laptop
```bash
pip install -r requirements.txt
python app.py
```
Open the printed link. Optional: paste a free Gemini key (https://aistudio.google.com/apikey) for AI-written questions.

## Run on Google Colab
```python
!git clone https://github.com/Vedansh1048596/TriByte.git
%cd TriByte
!pip install -q -r requirements.txt
!python app.py
```

## How the code is organised (`app.py`)
| Part | What it does |
|------|--------------|
| **A. Question engine** | Reads PDFs, prompts Gemini for JSON, validates it, offline fallback |
| **B. Game logic** | XP, streaks, lives, 50/50, scoring, leaderboard |
| **C. Look & feel** | CSS theme, HUD, question cards, results screen, layout |

## Team & contributions
| Member | Role | What they built |
|--------|------|-----------------|
| [Name 1] | AI / Backend | Part A: Gemini prompt, JSON validation, offline fallback, PDF reading |
| [Name 2] | Game / Frontend | Parts B + C: game mechanics, theme, screens |
| [Name 3] | Testing / Docs / Demo | Accuracy checks on sample notes, README, GitHub, demo script |

## 5-line PRD
- **User:** a student revising for a mid-sem or final (secondary: faculty, training teams).
- **Problem:** revision by re-reading is weak, and practice questions for their exact syllabus don't exist.
- **Must-haves:** notes → MCQ JSON, interactive quiz, score + explanations.
- **Stretch (done):** PDF upload, weak-topic report, game mechanics.
- **Success check:** a pasted unit becomes a 10-question game in under 2 minutes, with answers correct against the notes.

## 2-minute demo script
- **0:00** "Students re-read notes, which barely works. QuizQuest turns their own notes into a game."
- **0:20** Click *Load sample notes* (or paste the judge's notes), paste API key, click **Start Quest**.
- **0:40** Answer a few questions. Show the XP, the streak, the instant explanation and the 50/50 lifeline.
- **1:10** Get one or two wrong on purpose.
- **1:25** Show the results: rank, stars, **Revise these topics**, leaderboard.
- **1:40** "Free, no login, works offline too. Next: handwritten-note OCR and quiz export for faculty."
