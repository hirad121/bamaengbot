# BaMaEng Telegram Bot

BaMaEng is a Telegram bot that helps Farsi speakers learn English vocabulary, grammar, and pronunciation, with a small rewards system to encourage practice.
It's built with **FastAPI** and **python-telegram-bot**, uses an async database layer (SQLite or PostgreSQL), and is structured for deployment on **Google Cloud Run**.

*English quizzes • Farsi-first UX • Rewards for progress • Invite-based growth*

---

## 🚀 Features

### 📘 English Learning

#### **Vocabulary Quiz** (`/quiz`)
- Words and sentences  
- Directions: 🇬🇧 **EN→FA**, 🇮🇷 **FA→EN**, 🧠 **EN→EN**  
- Topic catalogs (travel, IELTS, migrate, etc.) + fully random mode  
- Level-based progression

#### **Grammar Quiz** (`/grammar`)
- Multiple-choice grammar questions (e.g., *to be*, articles, demonstratives…)  
- Topic-based levels with per-user tracking

#### **Pronunciation** (`/speech`)
- User sends English text  
- Bot returns an MP3 reading using ElevenLabs TTS

#### **Chat Helper** (`/chat`)
A Farsi-first support/teacher chatbot that:
- Explains how the bot works  
- Translates EN/FA  
- Provides short grammar corrections & examples  
- Uses user statistics for personalized feedback  

---

## 💰 Rewards & Membership

The bot rewards consistent practice and offers optional paid membership
tiers with extra daily limits. Balances, cashout requests, and referral
invites are all managed through in-bot commands (`/balance`, `/cashout`,
`/membership`, `/referrals`). Exact reward amounts, limits, and referral
mechanics are intentionally not documented publicly.

---

## 🧩 Bot UX

### **Farsi-First Interface**
- All prompts in Farsi with simple English support  
- Fully escaped MarkdownV2 messages  

### **Progressive Unlocks**
Features unlock gradually as the user engages more with the bot.

### **Dynamic Command Menu**
The available command menu adapts per user based on their progress and role.

---

## 🔧 Admin & Operations

The project includes an internal admin console and a set of scheduled
maintenance jobs (limit resets, expiry handling, notifications). Details
are intentionally not documented publicly.

### **Production-Ready Setup**
- Webhook-based bot (no polling)  
- `/health` endpoint via FastAPI  
- Telegram & internal Google IP allow-listing  
- Retry wrappers around Telegram API  
- Environment-variable based configuration  
- secrets loading via **Google Secret Manager**  

---

## 🛠 Tech Stack

### **Languages**
- Python 3.10

### **Frameworks**
- **FastAPI** – webhooks + HTTP layer  
- **python-telegram-bot** – bot logic + JobQueue  

### **Database**
- SQLite via `aiosqlite` (local dev)  
- PostgreSQL via `asyncpg` (production)

### **Cloud**
- Google Cloud Run  
- Google Cloud SQL (PostgreSQL)  
- Google Secret Manager  
- Optional bucket storage (audio/receipts)

### **Other Components**
- ElevenLabs API (text-to-speech)  
- OpenAI API (`/chat`)  
- `python-dotenv` for local `.env` support  

---

## 🏗 Architecture Overview

### **FastAPI App** (`main.py`)
Handles:
- DB initialization (`init_db`)  
- Registering scheduled jobs  
- Registering Telegram handlers  
- Setting Telegram webhook  
- Exposing endpoints:
  - `POST /webhook`
  - `GET /health`

### **Telegram Application**
- Commands:  
  `/start`, `/quiz`, `/grammar`, `/balance`, `/membership`, `/cashout`, `/referrals`, `/profile`, `/speech`, `/chat`, `/help`, `/agreement`
- Callback handlers for quiz answers, grammar, membership, referral actions  
- Text handlers for admin commands, profile edit, and free input  

### **Database Layer** (`app/db/database_helper.py`)
Async DB wrapper that:
- Manages SQLite or PostgreSQL connections  
- Exposes `execute`, `fetch_one`, `fetch_all`, `fetch_val`  
- Auto-converts SQL placeholders (`?` → `$1, $2, ...`) for Postgres  

---
