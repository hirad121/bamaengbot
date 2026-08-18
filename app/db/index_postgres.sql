-- User stats lookups
CREATE INDEX IF NOT EXISTS idx_user_stats_user_id 
ON user_stats(user_id);

-- Quiz user progress
CREATE INDEX IF NOT EXISTS idx_quiz_user_progress_user_id
ON quiz_user_progress(user_id);

-- Per-question stats
CREATE INDEX IF NOT EXISTS idx_quiz_user_question_stats_user_qid
ON quiz_user_question_stats(user_id, question_id);


-- Topic + completion checks
CREATE INDEX IF NOT EXISTS idx_quiz_user_question_stats_user_topic_completed_word
ON quiz_user_question_stats(user_id, topic, is_completed_word);

CREATE INDEX IF NOT EXISTS idx_quiz_user_question_stats_user_topic_completed_en
ON quiz_user_question_stats(user_id, topic, is_completed_en);

CREATE INDEX IF NOT EXISTS idx_quiz_user_question_stats_user_topic_completed_sentence
ON quiz_user_question_stats(user_id, topic, is_completed_sentence);


-- Quiz vocab level/topic lookups
CREATE INDEX IF NOT EXISTS idx_quiz_vocab_level_topic
ON quiz_vocab(level, topic);

-- Answer times cleanup
CREATE INDEX IF NOT EXISTS idx_quiz_user_answer_times_user_id
ON quiz_user_answer_times(user_id);


