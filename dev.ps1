# Local dev server with auto-reload: edit code or src/ingredient_checker/static/index.html, then refresh the browser.
# Needs litellm >= 1.81, kept in .devlibs (git-ignored) because the machine's default litellm is older.
$env:PYTHONPATH = "$PSScriptRoot\.devlibs;$PSScriptRoot\src"
$env:PYTHONIOENCODING = "utf-8"
python -W ignore -m uvicorn app:app --reload --reload-dir src --port 8000
