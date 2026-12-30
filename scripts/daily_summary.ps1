cd D:\Xinxuan\xinxuan\core
.\.venv\Scripts\Activate.ps1
python -c "from services.summarizer import summarize_date; print(summarize_date(None))"
python -c "from datetime import date, timedelta; from services.last_summary import set_last_summary_date; set_last_summary_date((date.today()-timedelta(days=1)).isoformat())"
