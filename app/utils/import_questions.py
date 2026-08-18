import json
import random
from app.config.settings import QUESTIONS_DIR, MODE
from app.db.database_helper import fetch_one, execute, fetch_all


if MODE == 'pro':
    from app.config.log import logger

if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)


async def quiz_load_question_from_level(user_id: int, quiz_type: str, mode: str, topic: str = None):


    if topic == "random":
        col = "level_random"
    elif topic:
        catalog_topics = quiz_get_catalog_topics()
        if topic in catalog_topics:
            index = catalog_topics.index(topic) + 1
            col = f"level_catalog_{index}"
        else:
            logger.warning(f"⚠️ Topic '{topic}' not found in catalog_topics. Defaulting to level_catalog_1")
            col = "level_catalog_1"
    else:
        col = "level_random"

    row = await fetch_one(
        f"SELECT {col} FROM quiz_user_progress WHERE user_id = ?", 
        (user_id,)
        ,
    )
    # logger.info("\n------31------ quiz_load_question_from_level  SELECT level_col quiz_user_progress\n")

    level = row[0] if row else 1
    levels_to_check = [level, level + 1]

    # Ensure topic is set before loop
    if not topic:
        topic = "random"

    for lvl in levels_to_check:
        if topic != "random":
            file_path = QUESTIONS_DIR / "catalogs" / topic / f"level_{lvl}.json"
        else:
            file_path = QUESTIONS_DIR / "random" / f"level_{lvl}.json"

        # Add fallback checks for different naming styles
        if not file_path.exists():
            # zero-padded with underscore → level_01.json
            alt_path = file_path.with_name(f"level_{lvl:02}.json")
            if alt_path.exists():
                file_path = alt_path
            else:
                # no underscore, zero-padded → level01.json
                alt_path2 = file_path.with_name(f"level{lvl:02}.json")
                if alt_path2.exists():
                    file_path = alt_path2

        # Skip if already imported
        row = await fetch_one(
            """
            SELECT 1 FROM quiz_vocab WHERE topic = ? AND level = ? AND is_imported = ? LIMIT 1
            """, (topic, lvl, True),
        )
        # logger.info("\n------32------ quiz_load_question_from_level  SELECT quiz_vocab to skip if imported\n")
        if row:
            continue # already imported

        if not file_path.exists():
            continue

        with open(file_path, encoding="utf-8") as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError:
                continue

        if not data:
            continue


        for item in data:
            await execute(
                """
                INSERT INTO quiz_vocab (
                    eng_word, eng_meaning, eng_sentence, far_word, far_sentence, topic, level, is_imported
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(eng_word, topic, level) DO NOTHING
                """,
                (
                    item.get("en_word"),
                    item.get("en_meaning"),
                    item.get("en_sentence"),
                    item.get("fa_word") or item.get("far_meaning"),
                    item.get("fa_sentence"),
                    topic,
                    lvl,
                    True,
                ),
            )
            # logger.info("\n------33------ quiz_load_question_from_level  INSERT INTO quiz_vocab\n")


    # Determine tracking column
    if mode == "mode_en_en":
        is_completed_col = "is_completed_en"
    elif quiz_type == "sentences":
        is_completed_col = "is_completed_sentence"
    else:
        is_completed_col = "is_completed_word"

    # Fetch a random, incomplete question from the current level

    row = None  # Start with empty result

    # Try both current and next level
    for lvl in levels_to_check:
        row = await fetch_one(
            f"""
            SELECT q.id, q.eng_word, q.eng_meaning, q.eng_sentence, q.far_word, q.far_sentence
            FROM quiz_vocab q
            LEFT JOIN quiz_user_question_stats s ON q.id = s.question_id AND s.user_id = ?
            WHERE q.level = ? AND q.topic = ?
            AND (s.question_id IS NULL OR s.{is_completed_col} = ?)
            ORDER BY RANDOM()
            LIMIT 1
            """, (user_id, lvl, topic, False),
        )
        # logger.info("\n------34------ quiz_load_question_from_level  SELECT quiz_vocab Try both current and next level\n")

        if row:
            level = lvl  # use correct level for distractors
            break

    if not row:
        return None

    question_id, en_word, en_meaning, en_sentence, fa_word, fa_sentence = row

    if quiz_type == "words":
        if mode == "mode_en_fa":
            question = en_word
            correct = fa_word
            distractor_field = "far_word"
        elif mode == "mode_fa_en":
            question = fa_word
            correct = en_word
            distractor_field = "eng_word"
        else:  # mode_en_en
            question = en_word
            correct = en_meaning
            distractor_field = "eng_sentence"
    else:
        if mode == "mode_en_fa":
            question = en_sentence
            correct = fa_sentence
            distractor_field = "far_sentence"
        elif mode == "mode_fa_en":
            question = fa_sentence
            correct = en_sentence
            distractor_field = "eng_sentence"
        else:
            question = en_meaning
            correct = en_word
            distractor_field = "eng_word"

    # Fetch distractors
    rows = await fetch_all(
        f"""
        SELECT {distractor_field} 
        FROM quiz_vocab
        WHERE topic = ? AND level = ? 
            AND {distractor_field} IS NOT NULL 
            AND {distractor_field} != ?
        """, 
        (topic, level, correct),
    )
    # logger.info("\n------35------ quiz_load_question_from_level  SELECT quiz_vocab Fetch distractors\n")
    
    distractors = [row[0] for row in rows]

    options = random.sample(distractors, k=min(3, len(distractors))) + [correct]
    random.shuffle(options)

    return {
        "question": question,
        "correct": correct,
        "options": options,
        "question_id": question_id,
        "eng_word": en_word,
        "eng_sentence": en_sentence,
        "level":level,
    }

#___________________________________________________________________________________________

def quiz_get_catalog_topics() -> list[str]:
    catalog_path = QUESTIONS_DIR / "catalogs"
    try:
        return [f.name for f in catalog_path.iterdir() if f.is_dir()]
    except Exception:
        return []

#___________________________________________________________________________________________

