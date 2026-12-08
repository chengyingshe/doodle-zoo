"""Reject upward application imports, including local imports in functions."""
import ast
from importlib.util import resolve_name
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / 'app'
errors = []
for layer, allowed in {'domain': {'domain', 'infra', 'config', 'world', 'core', 'imaging', 'thumbnails'},
                       'infra': {'infra', 'config'}}.items():
    for path in sorted((APP / layer).rglob('*.py')):
        package = '.'.join(('app', *path.relative_to(APP).parent.parts))
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                name = resolve_name('.' * node.level + (node.module or ''), package) if node.level else node.module
                names = [f'app.{alias.name}' for alias in node.names] if name == 'app' else [name]
            else:
                continue
            for name in names:
                if name and name.startswith('app.') and name.split('.')[1] not in allowed:
                    errors.append(f'{path.relative_to(APP.parent)}:{node.lineno}: {layer} imports {name}')
if errors:
    raise SystemExit('\n'.join(errors))
print('Layer imports OK')
