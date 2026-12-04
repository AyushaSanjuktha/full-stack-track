import json
from dataclasses import asdict, dataclass
from pathlib import Path
@dataclass
class Task:
    id: int
    title: str
    done: bool = False
class TaskFileError(Exception):
    """Raised when a task file cannot be read or written."""
def load_tasks(path: Path) -> list[Task]:
    """Read tasks from a JSON file. Return an empty list if the file is missing."""
    if not path.exists():
        return []
    try:
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
        return [Task(**item) for item in data]
    except json.JSONDecodeError as error:
        raise TaskFileError(f"Could not read tasks from {path}") from error
    except OSError as error:
        raise TaskFileError(f"Could not read tasks from {path}") from error
    except TypeError as error:
        raise TaskFileError(f"Could not read tasks from {path}") from error

def save_tasks(path: Path, tasks: list[Task]) -> None:
    """Save tasks to a JSON file."""
    try:
        data = [asdict(task) for task in tasks]
        text = json.dumps(data, indent=2)
        path.write_text(text, encoding="utf-8")
    except OSError as error:
        raise TaskFileError(f"Could not save tasks to {path}") from error
    except TypeError as error:
        raise TaskFileError(f"Could not save tasks to {path}") from error
