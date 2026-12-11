"""Clear the erroneous executable-stack flag in the pinned CTranslate2 4.4 wheel."""
from pathlib import Path
import subprocess

libraries = list(Path('/usr/local/lib/python3.12/site-packages/ctranslate2.libs').glob('libctranslate2-*.so.*'))
if len(libraries) != 1:
    raise RuntimeError(f'Expected one CTranslate2 shared library, found {len(libraries)}')
library = libraries[0]
subprocess.run(['patchelf', '--clear-execstack', str(library)], check=True)
print('Cleared executable-stack flag:', library.name)
