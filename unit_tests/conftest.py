import sys
from pathlib import Path

# Make sure that the tests run against the copy of Silicon they are part of. The test files append the root of the repository
# to sys.path, which is not enough if another copy is reachable through PYTHONPATH: that would come first and get tested instead.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

collect_ignore = ["test_utils.py"]
