import re
import difflib

def normalize(line: str) -> str:
    # lower case
    line = line.lower()
    # remove comments
    line = line.split("#", 1)[0]
    return line.strip()

def most_similar(line, candidates, threshold=0.70):
    best_match = None
    best_ratio = 0
    for (lineno, candidate) in candidates:
        ratio = difflib.SequenceMatcher(None, line, candidate).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_match = (lineno, candidate)
    return best_match if best_ratio >= threshold else None

def compare_files(file1, file2):
    with open(file1, "r", encoding="utf-8") as f1, open(file2, "r", encoding="utf-8") as f2:
        lines1 = [(i+1, normalize(line)) for i, line in enumerate(f1) if normalize(line)]
        lines2 = [(i+1, normalize(line)) for i, line in enumerate(f2) if normalize(line)]

    text1 = {line for _, line in lines1}
    text2 = {line for _, line in lines2}

    only_in_file1 = [(lineno, line) for lineno, line in lines1 if line not in text2]
    only_in_file2 = [(lineno, line) for lineno, line in lines2 if line not in text1]

    print("\n🔹 Lines in   pro  but not in   dev  :\n")
    for lineno, line in only_in_file1:
        print(f"{lineno} pro --> {line}")
        match = most_similar(line, only_in_file2)
        if match:
            m_lineno, m_line = match
            print(f"{m_lineno} dev --> {m_line}")
        print()

    print("\n\n🔹 Lines in   dev  but not in   pro  :\n")
    for lineno, line in only_in_file2:
        print(f"{lineno} dev --> {line}")
        match = most_similar(line, only_in_file1)
        if match:
            m_lineno, m_line = match
            print(f"{m_lineno} pro --> {m_line}")
        print()
