import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from harness.client import script_main

if __name__ == "__main__":
    script_main("evaluate_product_safety")
