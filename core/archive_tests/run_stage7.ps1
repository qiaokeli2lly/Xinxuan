cd $PSScriptRoot
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python verify_stage7.py
