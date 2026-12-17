"""One prepared view per user. The file contains JSON and numeric arrays, never Python objects."""
import hashlib
import json
import os
from pathlib import Path
import platform
import tempfile
import zipfile

import numpy as np


def key(req, tokens, data):
    import numba
    import scipy
    import shapely
    from archkit import project, draw
    from . import idbuf, hidden, __version__
    group = [dict(g, layer=g.get('layer') == 'TEXTURE') for g in req['groups']]
    inputs = dict(req, groups=group)
    versions = (__version__, platform.python_version(), platform.platform(), platform.machine(), np.__version__,
                numba.__version__, scipy.__version__, shapely.__version__, shapely.geos_version)
    env = {k: v for k, v in os.environ.items() if k.startswith(('OMP_', 'NUMBA_', 'NPY_', 'OPENBLAS_', 'MKL_'))}
    params = json.dumps([inputs, tokens, versions, env], sort_keys=True).encode()
    digest = hashlib.sha256(params)
    for part in (*data, *(Path(p).read_bytes() for p in (__file__, hidden.__file__, idbuf.__file__,
                                                         project.__file__, draw.__file__))):
        digest.update(len(part).to_bytes(8, 'little'))
        digest.update(part)
    return digest.hexdigest()


def path():
    root = Path(os.getenv('XDG_CACHE_HOME') or Path.home() / '.cache')
    return root / 'hidden-lines' / 'view.npz'


def load(stamp):
    try:
        with np.load(path(), allow_pickle=False) as z:
            if z['stamp'].item() != stamp:
                return
            meta = json.loads(z['meta'].tobytes())
            return meta, {k: z[k] for k in z.files if k not in ('meta', 'stamp')}
    except (OSError, EOFError, ValueError, KeyError, zipfile.BadZipFile):
        return


def save(stamp, meta, arrays):
    dst = path()
    def plain(v):
        return v.tolist()
    raw = json.dumps(meta, default=plain, separators=(',', ':')).encode()
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as f:
            tmp = Path(f.name)
            np.savez(f, stamp=stamp, meta=np.frombuffer(raw, np.uint8), **arrays)
        tmp.replace(dst)
    except OSError:
        if 'tmp' in locals():
            tmp.unlink(missing_ok=True)
