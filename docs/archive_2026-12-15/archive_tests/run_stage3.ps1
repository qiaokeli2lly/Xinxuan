cd $PSScriptRoot
.\.venv\Scripts\Activate.ps1
python seed_identity.py
python verify_stage3.py
