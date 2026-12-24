"""The KiCad install the integration tests run on. KFP_REQUIRE_KICAD=1 (set in the CI job with KiCad) makes a test
module that would skip itself fail instead."""
import os
import shutil

from kicad_fab_package import config


def _demos(cli):
    """KiCad's demos folder: beside its 3-D model folder, which itself need not be installed."""
    for models in config.kicad_3dmodel_candidates(cli):
        p = os.path.join(os.path.dirname(models), 'demos')
        if os.path.isdir(p):
            return p
    return None


CLI = config.find_kicad_cli()
CLI = CLI if CLI and os.path.isfile(CLI) else None
MAJOR = config.kicad_cli_version(CLI)[1] or 0
HAS_PCBNEW = MAJOR in config.PCBNEW_MAJORS
KPY = config.find_kicad_python(None, CLI) if CLI else None
DEMOS = _demos(CLI) if CLI else None


def missing():
    """Why the KiCad tests cannot run here, or None."""
    return ('KFP_SKIP_INTEGRATION is set' if os.environ.get('KFP_SKIP_INTEGRATION') else
            'git not found' if not shutil.which('git') else
            'kicad-cli not found' if not CLI else
            'KiCad 9 or newer needed' if MAJOR < config.KICAD_MAJORS[0] else
            'KiCad python not found' if HAS_PCBNEW and not (KPY and os.path.isfile(KPY)) else None)


def skip_reason(reason):
    """reason (a text or None) for unittest.skipIf, unless KiCad is required here."""
    if reason and os.environ.get('KFP_REQUIRE_KICAD'):
        raise RuntimeError('KFP_REQUIRE_KICAD is set, but the KiCad tests cannot run: ' + reason)
    return reason
