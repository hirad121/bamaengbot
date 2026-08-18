
PRAGMA foreign_keys = ON;


CREATE TABLE IF NOT EXISTS user_need_referral (
    user_id INTEGER PRIMARY KEY,
    username TEXT UNIQUE,
    created_at TEXT
);



CREATE TABLE IF NOT EXISTS user_stats (
    user_id INTEGER PRIMARY KEY,
    has_completed_count INTEGER DEFAULT 0,
    has_started BOOLEAN DEFAULT 0,
    agreement_accepted BOOLEAN DEFAULT 0,
    max_users_message_count INTEGER DEFAULT 0,
    blocked_due_to_max_users BOOLEAN DEFAULT 0,
    username TEXT UNIQUE,
    user_full_name TEXT DEFAULT NULL,
    age INTEGER DEFAULT 1,
    user_email TEXT UNIQUE DEFAULT NULL,
    chat_char_used INT DEFAULT 0,
    chat_count_used INT DEFAULT 0,
    card_number TEXT UNIQUE DEFAULT NULL,
    bank_name TEXT DEFAULT NULL,
    phone_number TEXT UNIQUE,
    correct INTEGER DEFAULT 0,
    incorrect INTEGER DEFAULT 0,
    question_number INTEGER DEFAULT 0,
    total_vocab_time REAL DEFAULT 0,
    average_vocab_time REAL DEFAULT 0,
    request_count INTEGER DEFAULT 0,
    total_requests INTEGER DEFAULT 0,
    extra_requests INTEGER DEFAULT 0,
    bonus_given_for_5x_incorrect INTEGER DEFAULT 0,
    last_activity TEXT,
    last_request_date TEXT DEFAULT NULL,
    last_unlocked_global INTEGER DEFAULT 0,
    join_date TEXT DEFAULT NULL,
    member_stat TEXT DEFAULT 'none',
    member_counter INTEGER DEFAULT 0,
    membership_expiry INTEGER DEFAULT 0,
    member_since TEXT DEFAULT NULL,
    member_requested TEXT DEFAULT NULL,
    limit_reached BOOLEAN DEFAULT 0,
    characters_left INTEGER DEFAULT 0,
    blocked BOOLEAN DEFAULT 0,
    requested_amount REAL DEFAULT 0.0,
    cash_out_counter INTEGER DEFAULT 0,
    cash_out_stat TEXT DEFAULT NULL,
    total_cashout INTEGER DEFAULT 0,
    total_cashin INTEGER DEFAULT 0,
    gold_type TEXT DEFAULT NULL,
    cash_out_this_month INTEGER DEFAULT 0,
    last_cash_out TEXT DEFAULT NULL
);



CREATE TABLE IF NOT EXISTS quiz_user_answer_times (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    response_time REAL NOT NULL, -- seconds taken to answer
    answered_at TEXT NOT NULL,   -- timestamp of answer
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);



CREATE TABLE IF NOT EXISTS quiz_vocab (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    eng_word TEXT NOT NULL,
    eng_meaning TEXT NOT NULL,
    eng_sentence TEXT NOT NULL,
    far_word TEXT NOT NULL,
    far_sentence TEXT NOT NULL,
    topic TEXT,
    level INTEGER NOT NULL DEFAULT 1,
    correct_count INTEGER DEFAULT 0,
    incorrect_count INTEGER DEFAULT 0,
    is_imported BOOLEAN DEFAULT 0
);



CREATE TABLE IF NOT EXISTS quiz_user_progress (
    user_id INTEGER PRIMARY KEY,
    level_random INTEGER NOT NULL DEFAULT 1,
    level_catalog_1 INTEGER NOT NULL DEFAULT 1,
    level_catalog_2 INTEGER NOT NULL DEFAULT 1,
    level_catalog_3 INTEGER NOT NULL DEFAULT 1,
    level_catalog_4 INTEGER NOT NULL DEFAULT 1,
    level_catalog_5 INTEGER NOT NULL DEFAULT 1,
    USDT_address TEXT DEFAULT NULL,
    total_usdt_earned REAL DEFAULT 0.0,
    current_usdt_amount REAL DEFAULT 0.0,
    today_usdt_amount REAL DEFAULT 0.0,
    last_requested_amount REAL DEFAULT 0.0,
    totalUSDTOut REAL DEFAULT 0.0,
    usdt_correct_sentence INTEGER DEFAULT 0,
    usdt_correct_grammar INTEGER DEFAULT 0,
    usdt_completed_word INTEGER DEFAULT 0,
    usdt_completed_en_3 INTEGER DEFAULT 0,
    usdt_level INTEGER DEFAULT 0,
    usdt_referral INTEGER DEFAULT 0,
    usdt_referral_progress INTEGER DEFAULT 0,
    usdt_limit_notified BOOLEAN DEFAULT 0,
    kimdi BOOLEAN DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);



CREATE TABLE IF NOT EXISTS quiz_missed_usdt (
    user_id INTEGER PRIMARY KEY,
    usdt_correct_sentence INTEGER DEFAULT 0,
    usdt_correct_grammar INTEGER DEFAULT 0,
    usdt_completed_word INTEGER DEFAULT 0,
    usdt_completed_en_3 INTEGER DEFAULT 0,
    usdt_level INTEGER DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE

);



CREATE TABLE IF NOT EXISTS quiz_user_question_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    level INTEGER DEFAULT 1,
    eng_word TEXT,
    eng_sentence TEXT,
    correct_word_count INTEGER DEFAULT 0,
    correct_sentence_count INTEGER DEFAULT 0,
    correct_en_count INTEGER DEFAULT 0,
    incorrect_word_count INTEGER DEFAULT 0,
    incorrect_sentence_count INTEGER DEFAULT 0,
    incorrect_en_count INTEGER DEFAULT 0,
    is_completed_word BOOLEAN DEFAULT 0,
    is_completed_sentence BOOLEAN DEFAULT 0,
    is_completed_en BOOLEAN DEFAULT 0,
    topic TEXT,
    UNIQUE(user_id, question_id),
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);



CREATE TABLE IF NOT EXISTS referrals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    referrer_username TEXT NOT NULL,
    referrer_id INTEGER NOT NULL,
    referred_username TEXT NOT NULL,
    referred_user_id INTEGER UNIQUE,
    reward_given BOOLEAN DEFAULT 0,
    referred_earned_reward REAL DEFAULT 0.0,
    created_at TEXT,
    FOREIGN KEY (referrer_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);



CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    username TEXT,
    type TEXT NOT NULL CHECK(type IN ('cashout', 'cashin')),
    amount_tooman INTEGER NOT NULL,
    created_at TEXT,
    receipt_name TEXT,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);



CREATE TABLE IF NOT EXISTS user_flags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    username TEXT,
    reason TEXT NOT NULL,
    created_at TEXT,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);



CREATE TABLE IF NOT EXISTS notify_new_member (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    count INTEGER DEFAULT 3,
    date_requested TEXT
);



CREATE TABLE IF NOT EXISTS app_limits (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    usdt_to_tooman INTEGER NOT NULL,
    max_members INTEGER NOT NULL,
    max_users INTEGER NOT NULL
);


CREATE TABLE IF NOT EXISTS user_unlocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    threshold INTEGER NOT NULL,   -- e.g. 5, 10, 15, 20...
    unlocked_at TEXT NOT NULL,    -- timestamp when unlock happened (ISO string)

    UNIQUE(user_id, threshold),   -- prevent duplicates
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);


-- Track grammar levels per user
CREATE TABLE IF NOT EXISTS grammar_user_progress (
    user_id INTEGER PRIMARY KEY,
    current_topic TEXT DEFAULT '01_to_be_present_simple',
    current_level INTEGER DEFAULT 1,
    grammer_completed_counter INTEGER DEFAULT 0,
    correct_grammar INTEGER DEFAULT 0,
    incorrect_grammar INTEGER DEFAULT 0,
    grammar_q_number INTEGER DEFAULT 0,
    total_grammar_time REAL DEFAULT 0,
    average_grammar_time REAL DEFAULT 0,
    completed_levels INTEGER DEFAULT 0,
    total_grammar_usdt_earned REAL DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);

-- Track performance per grammar question
CREATE TABLE IF NOT EXISTS grammar_user_question_stats (
    user_id INTEGER,
    question_id INTEGER,
    topic TEXT DEFAULT '01_to_be_present_simple',
    level INTEGER DEFAULT 1,
    correct_count INTEGER DEFAULT 0,
    incorrect_count INTEGER DEFAULT 0,
    is_completed_grammar INTEGER DEFAULT 0,
    PRIMARY KEY (user_id, question_id, topic, level),
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);


CREATE TABLE IF NOT EXISTS interest (
    user_id INTEGER PRIMARY KEY,
    amount_locked REAL DEFAULT 0.0,
    unlock_in_days INTEGER DEFAULT 0,
    last_locked TEXT,
    redeemed_date TEXT,
    total_interest REAL DEFAULT 0.0,
    locked_counter INTEGER DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);
