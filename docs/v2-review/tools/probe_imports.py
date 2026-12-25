# Evidence tool for docs/v2-review/10-CORE-RUNTIME-SPLIT.md. Usage (run from backend/, inside a venv without the heavy packages):
#   AI_MODE=mock python -I probe_imports.py <path-to-backend>
"""Import backend `app` with only core deps; stub and record every missing top-level module."""
import importlib.abc, importlib.machinery, sys, types, traceback
missing = []
STUBBED = set()
HEAVY = {'edge_tts','yt_dlp','numpy','sentence_transformers','faster_whisper','ctranslate2','torch','azure','pypdf','docx','wordsegment','eng_to_ipa','demucs','torchaudio','aiohttp'}
class Stub(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path, target=None):
        root = name.split('.')[0]
        if root not in HEAVY:
            return None
        stubbed = root in STUBBED
        if not stubbed and (root in sys.modules or importlib.machinery.PathFinder.find_spec(root) is not None):
            return None
        STUBBED.add(root)
        frame = traceback.extract_stack()[:-1]
        where = next((f"{f.filename.split('/backend/')[-1]}:{f.lineno}" for f in reversed(frame) if '/backend/' in f.filename), '?')
        missing.append((name, where))
        return importlib.machinery.ModuleSpec(name, self, is_package=True)
    def create_module(self, spec):
        m = types.ModuleType(spec.name); m.__path__ = []
        m.__getattr__ = lambda attr: type(attr, (), {})
        return m
    def exec_module(self, module): pass
sys.path.insert(0, sys.argv[1])
sys.meta_path.append(Stub())
import app  # noqa
for n, w in missing: print("MISSING", n, "imported at", w)
print("app imported; routes:", len(app.app.routes))
