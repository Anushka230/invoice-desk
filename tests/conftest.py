import os
import sys
from pathlib import Path

os.environ["TRIAGE_NO_LLM"] = "1"
os.environ["TRIAGE_FAST"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
