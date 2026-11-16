cd $PSScriptRoot
.\.venv\Scripts\Activate.ps1
python verify_stage10.py
python export_openapi.py
