"""The quiz (docs/quiz.md): generating questions from the KB, approving and publishing them. The API that
serves them is in api.py.

generate.py   write (LLM) -> check (code) -> review (LLM) -> appended to the draft file
publish.py    proofread (LLM) -> the draft's approved questions moved to the live file, with ids
questions.py  the question files: format, the check, loading and saving, picking a quiz
llm.py        complete(): the only code that knows which LLM runs
prompts/      the LLM prompts, as plain text
"""
