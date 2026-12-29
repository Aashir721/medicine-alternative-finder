# Contributing

Bug reports and ideas are welcome as GitHub issues. For a wrong medicine entry, give the country, the brand name, what the app shows and where the correct information can be checked.

## Changing the code

1. Set up: `cd Python_App`, `python -m venv .venv`, `.venv\Scripts\python -m pip install -r requirements.txt`.
2. Run the tests: `.venv\Scripts\python -m unittest discover -s tests` (Node.js is needed for the JavaScript tests).
3. The Android page is generated. After changing the search logic or the data, run `gen_apk.py` instead of editing `www/` by hand.

Do not add personal data, signing keys or passwords to a commit.
