"""Read-only validation of a catalogued path. Never relocate or modify input media."""
from pathlib import Path

def portable_leaf(folder, relative):
    root=Path(folder);rel=Path(relative)
    if rel.is_absolute() or '..' in rel.parts:return None
    f=root/rel
    try:
        if root.is_symlink() or any((root/p).is_symlink() for p in [rel,*rel.parents]): return None
        if not f.resolve().is_relative_to(root.resolve()) or not f.is_file():return None
        return f
    except (OSError, RuntimeError):return None

