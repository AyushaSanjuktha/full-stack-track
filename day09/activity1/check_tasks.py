from pathlib import Path
import tempfile

from ticket import Ticket
from tasks import Task, load_tasks, save_tasks, TaskFileError


# Create a temporary folder
d = Path(tempfile.mkdtemp())
p = d / "tasks.json"

# Test missing file
assert load_tasks(p) == []

# Test saving and loading tasks
save_tasks(p, [Task(1, "Buy milk"), Task(2, "Walk", True)])

loaded = load_tasks(p)

assert loaded == [
    Task(1, "Buy milk", False),
    Task(2, "Walk", True)
]

# Test invalid JSON
p.write_text("{bad", encoding="utf-8")

try:
    load_tasks(p)
    raise SystemExit("Expected TaskFileError")
except TaskFileError:
    pass

print("All task tests passed!")


