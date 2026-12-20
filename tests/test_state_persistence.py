import os
from pathlib import Path
from ouroboros.state_persistence import _state_path

def test_state_path_basename():
    repo_root = Path('/tmp/repo')
    filename = 'state.json'
    path = _state_path(repo_root, filename)
    assert os.path.basename(path) == filename

def test_state_path_equals_join():
    repo_root = Path('/tmp/repo')
    filename = 'state.json'
    path = _state_path(repo_root, filename)
    assert str(path) == os.path.join(str(repo_root), filename)
