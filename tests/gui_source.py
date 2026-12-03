"""Inspect Qt workspace methods without importing Qt or accessing the game."""
import ast
from pathlib import Path

GUI = Path(__file__).resolve().parents[1] / 'src/vh_engine/gui'


def gui_methods():
    result = {}
    for filename, owner in [('app.py', 'Main'), ('animation_workspace.py', 'AnimationWorkspace'),
                            ('effects_workspace.py', 'EffectsWorkspace')]:
        tree = ast.parse((GUI / filename).read_text(encoding='utf-8'))
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == owner)
        for node in cls.body:
            if isinstance(node, ast.FunctionDef):
                if node.name in result:
                    raise AssertionError(f'Duplicate workspace method: {node.name}')
                result[node.name] = node
    return result
