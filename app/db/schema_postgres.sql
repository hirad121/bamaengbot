-- schema_postgres.sql


CREATE TABLE IF NOT EXISTS user_need_referral (
    user_id BIGINT PRIMARY KEY,
    username TEXT UNIQUE,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS user_stats (
    user_id BIGINT PRIMARY KEY,
    has_completed_count INTEGER DEFAULT 0,
    has_started BOOLEAN DEFAULT FALSE,
    agreement_accepted BOOLEAN DEFAULT FALSE,
    max_users_message_count INT DEFAULT 0,
    blocked_due_to_max_users BOOLEAN DEFAULT FALSE,
    username TEXT UNIQUE,
    user_full_name TEXT,
    age INT DEFAULT 1,
    user_email TEXT UNIQUE,
    chat_char_used INT DEFAULT 0,
    chat_count_used INT DEFAULT 0,
    card_number TEXT UNIQUE,
    bank_name TEXT,
    phone_number TEXT UNIQUE,
    correct INT DEFAULT 0,
    incorrect INT DEFAULT 0,
    question_number INT DEFAULT 0,
    total_vocab_time NUMERIC(12,4) DEFAULT 0,
    average_vocab_time NUMERIC(12,4) DEFAULT 0,
    request_count INT DEFAULT 0,
    total_requests INT DEFAULT 0,
    extra_requests INT DEFAULT 0,
    bonus_given_for_5x_incorrect INT DEFAULT 0,
    last_activity TIMESTAMPTZ,
    last_request_date TIMESTAMPTZ,
    last_unlocked_global INTEGER DEFAULT 0,
    join_date TIMESTAMPTZ DEFAULT now(),
    member_stat TEXT DEFAULT 'none',
    member_counter INT DEFAULT 0,
    membership_expiry INT DEFAULT 0,
    member_since TIMESTAMPTZ,
    member_requested TIMESTAMPTZ,
    limit_reached BOOLEAN DEFAULT FALSE,
    characters_left INT DEFAULT 0,
    blocked BOOLEAN DEFAULT FALSE,
    requested_amount NUMERIC(12,4) DEFAULT 0.0,
    cash_out_counter INT DEFAULT 0,
    cash_out_stat TEXT,
    total_cashout NUMERIC(12,4) DEFAULT 0,
    total_cashin NUMERIC(12,4) DEFAULT 0,
    gold_type TEXT,
    cash_out_this_month NUMERIC(12,4) DEFAULT 0,
    last_cash_out TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS quiz_user_answer_times (
    id SERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    question_id INT NOT NULL,
    response_time NUMERIC(8,3) NOT NULL,
    answered_at TIMESTAMPTZ NOT NULL,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS quiz_vocab (
    id SERIAL PRIMARY KEY,
    eng_word TEXT NOT NULL,
    eng_meaning TEXT NOT NULL,
    eng_sentence TEXT NOT NULL,
    far_word TEXT NOT NULL,
    far_sentence TEXT NOT NULL,
    topic TEXT,
    level INT NOT NULL DEFAULT 1,
    correct_count INT DEFAULT 0,
    incorrect_count INT DEFAULT 0,
    is_imported BOOLEAN DEFAULT FALSE,

    -- Prevent duplicate entries of the same word in the same topic & level
    UNIQUE (eng_word, topic, level)
);

CREATE TABLE IF NOT EXISTS quiz_user_progress (
    user_id BIGINT PRIMARY KEY,
    level_random INT NOT NULL DEFAULT 1,
    level_catalog_1 INT NOT NULL DEFAULT 1,
    level_catalog_2 INT NOT NULL DEFAULT 1,
    level_catalog_3 INT NOT NULL DEFAULT 1,
    level_catalog_4 INT NOT NULL DEFAULT 1,
    level_catalog_5 INT NOT NULL DEFAULT 1,
    USDT_address TEXT,
    total_usdt_earned NUMERIC(12,4) DEFAULT 0.0,
    current_usdt_amount NUMERIC(12,4) DEFAULT 0.0,
    today_usdt_amount NUMERIC(12,4) DEFAULT 0.0,
    last_requested_amount NUMERIC(12,4) DEFAULT 0.0,
    totalUSDTOut NUMERIC(12,4) DEFAULT 0.0,
    usdt_correct_sentence INT DEFAULT 0,
    usdt_correct_grammar INT DEFAULT 0,
    usdt_completed_word INT DEFAULT 0,
    usdt_completed_en_3 INT DEFAULT 0,
    usdt_level INT DEFAULT 0,
    usdt_referral INT DEFAULT 0,
    usdt_referral_progress INT DEFAULT 0,
    usdt_limit_notified BOOLEAN DEFAULT FALSE,
    kimdi BOOLEAN DEFAULT FALSE,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS quiz_missed_usdt (
    user_id BIGINT PRIMARY KEY,
    usdt_correct_sentence INT DEFAULT 0,
    usdt_correct_grammar INT DEFAULT 0,
    usdt_completed_word INT DEFAULT 0,
    usdt_completed_en_3 INT DEFAULT 0,
    usdt_level INT DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS quiz_user_question_stats (
    id SERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    question_id INT NOT NULL,
    level INT DEFAULT 1,
    eng_word TEXT,
    eng_sentence TEXT,
    correct_word_count INT DEFAULT 0,
    correct_sentence_count INT DEFAULT 0,
    correct_en_count INT DEFAULT 0,
    incorrect_word_count INT DEFAULT 0,
    incorrect_sentence_count INT DEFAULT 0,
    incorrect_en_count INT DEFAULT 0,
    is_completed_word BOOLEAN DEFAULT FALSE,
    is_completed_sentence BOOLEAN DEFAULT FALSE,
    is_completed_en BOOLEAN DEFAULT FALSE,
    topic TEXT,
    mode TEXT DEFAULT 'mode_en_fa',
    CONSTRAINT valid_mode CHECK (mode IN ('mode_en_fa', 'mode_fa_en', 'mode_en_en')),
    UNIQUE(user_id, question_id, mode),
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS referrals (
    id SERIAL PRIMARY KEY,
    referrer_username TEXT NOT NULL,
    referrer_id BIGINT NOT NULL,
    referred_username TEXT NOT NULL,
    referred_user_id BIGINT UNIQUE,
    reward_given BOOLEAN DEFAULT FALSE,
    referred_earned_reward NUMERIC(12,4) DEFAULT 0.0,
    created_at TIMESTAMPTZ DEFAULT now(),
    FOREIGN KEY (referrer_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS transactions (
    id SERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    username TEXT,
    type TEXT NOT NULL CHECK(type IN ('cashout', 'cashin')),
    amount_tooman NUMERIC(12,4) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    receipt_name TEXT,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS user_flags (
    id SERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    username TEXT,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS notify_new_member (
    user_id BIGINT PRIMARY KEY,
    username TEXT,
    count INT DEFAULT 3,
    date_requested TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS app_limits (
    id INT PRIMARY KEY CHECK (id = 1),
    usdt_to_tooman INT NOT NULL,
    max_members INT NOT NULL,
    max_users INT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_unlocks (
    id SERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    condition_key TEXT NOT NULL,
    threshold INT NOT NULL,
    unlocked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(user_id, condition_key, threshold),
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS grammar_user_progress (
    user_id BIGINT PRIMARY KEY,
    current_topic TEXT DEFAULT '01_to_be_present_simple',
    current_level INT DEFAULT 1,
    grammer_completed_counter INT DEFAULT 0,
    correct_grammar INT DEFAULT 0,
    incorrect_grammar INT DEFAULT 0,
    grammar_q_number INT DEFAULT 0,
    total_grammar_time NUMERIC(12,4) DEFAULT 0,
    average_grammar_time NUMERIC(12,4) DEFAULT 0,
    completed_levels INT DEFAULT 0,
    total_grammar_usdt_earned NUMERIC(12,4) DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS grammar_user_question_stats (
    user_id BIGINT,
    question_id INT,
    topic TEXT DEFAULT '01_to_be_present_simple',
    level INT DEFAULT 1,
    correct_count INT DEFAULT 0,
    incorrect_count INT DEFAULT 0,
    is_completed_grammar BOOLEAN DEFAULT FALSE,
    PRIMARY KEY (user_id, question_id, topic, level),
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS interest (
    user_id BIGINT PRIMARY KEY,
    amount_locked NUMERIC(12,4) DEFAULT 0.0,
    unlock_in_days INT DEFAULT 0,
    last_locked TIMESTAMPTZ,
    redeemed_date TIMESTAMPTZ,
    total_interest NUMERIC(12,4) DEFAULT 0.0,
    locked_counter INT DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES user_stats(user_id) ON DELETE CASCADE
);
