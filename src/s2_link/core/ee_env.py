"""Earth Engine library discovery, sign-in and initialisation. No qgis imports.

Order of discovery (skill: architecture.md):
1. ``import ee`` (earthengine-api installed in QGIS Python);
2. the official "Google Earth Engine" QGIS plugin's ``extlibs`` folder, APPENDED to sys.path;
3. otherwise a clear message.

All functions that talk to Earth Engine block: call them from a QgsTask, never from the GUI thread.
"""

import importlib
import logging
import os
import sys
import threading

_lock = threading.Lock()
_initialised_project = None

INSTALL_HINT = ("The Earth Engine library was not found. Install the 'Google Earth Engine' plugin from "
                "Plugins > Manage and Install Plugins, restart QGIS, then try again.")
ACCESS_URL = 'https://developers.google.com/earth-engine/guides/access'


class EEError(Exception):
    """An Earth Engine problem, with a message in plain words for the user."""


def load_ee(extlibs_candidates=()):
    """Return the ``ee`` module, or raise EEError with an install hint."""
    # the Google API client logs every retry (with request URLs) as a warning; the plugin reports errors itself
    logging.getLogger('googleapiclient.http').setLevel(logging.ERROR)
    try:
        return importlib.import_module('ee')
    except ImportError:
        pass
    for path in extlibs_candidates:
        if path and os.path.isdir(path) and os.path.isdir(os.path.join(path, 'ee')):
            if path not in sys.path:
                sys.path.append(path)          # append, never insert: don't shadow QGIS's own libraries
            try:
                return importlib.import_module('ee')
            except ImportError:
                continue
    raise EEError(INSTALL_HINT)


def credentials_path(ee):
    return ee.oauth.get_credentials_path()


def has_credentials(ee):
    return os.path.exists(credentials_path(ee))


def explain(exc):
    """Translate common Earth Engine / Google errors into plain words."""
    msg = str(exc)
    low = msg.lower()
    if isinstance(exc, EEError):
        return msg
    if 'not registered' in low or 'not been registered' in low:
        return ('This Cloud project is not registered for Earth Engine. Register it (free for non-commercial use) '
                f'at {ACCESS_URL}, then test again.')
    if 'has not been used in project' in low or 'api has not been used' in low or 'is disabled' in low:
        return ('The Earth Engine API is not enabled on this Cloud project. Enable "Google Earth Engine API" in the '
                'Google Cloud console (APIs & Services), wait a minute, then test again.')
    if 'serviceusage' in low or ('permission' in low and 'denied' in low) or 'caller does not have permission' in low:
        return ('Your Google account has no permission to use Earth Engine in this project. Check the project ID, '
                'or ask the project owner to give you the "Earth Engine Resource Viewer/Writer" and '
                '"Service Usage Consumer" roles.')
    if ('invalid_grant' in low or 'reauth' in low or 'token has been expired' in low
            or ('refresh' in low and 'token' in low)):
        return 'Your Google sign-in has expired. Click "Sign in with Google" again.'
    if 'please authorize access' in low or ('credentials' in low and ('not found' in low or 'no ' in low)):
        return 'You are not signed in to Earth Engine yet. Click "Sign in with Google".'
    if 'asset' in low and ('not found' in low or 'does not exist' in low):
        return ('An Earth Engine dataset could not be opened (not found, or no access). Try again later; if it '
                'persists, the data catalogue may have changed: please report it.')
    if 'no project found' in low or ('project' in low and 'not found' in low):
        return 'This Cloud project ID was not found. Check the spelling (the ID, not the project name).'
    if 'computation timed out' in low:
        return ('Earth Engine stopped the calculation because it took too long (its limit is a few minutes per '
                'request). Use a shorter period, a smaller area or a larger pixel size, then run again.')
    if 'memory limit' in low or 'user memory' in low:
        return ('The request is too big for Earth Engine\'s memory limit. Use a shorter period, a smaller area or '
                'a larger pixel size, then run again.')
    if 'too many pixels' in low or 'request payload size' in low or 'must be less than or equal to' in low:
        return ('The image is too large for one Earth Engine download. Choose a larger pixel size or a smaller '
                'area.')
    if 'too many concurrent' in low or 'too many requests' in low or 'quota' in low or 'rate limit' in low:
        return ('Earth Engine is busy with too many requests from your project right now. Wait a minute and try '
                'again (a shorter period also helps).')
    if 'timed out' in low or 'connection' in low or 'name resolution' in low or 'unreachable' in low:
        return 'Earth Engine could not be reached. Check the internet connection (or proxy) and try again.'
    return msg.strip().splitlines()[0] if msg.strip() else exc.__class__.__name__


def authenticate(ee):
    """Open the browser for Google sign-in and store the credentials. Blocks until done."""
    ee.Authenticate(auth_mode='localhost', force=True)
    if not has_credentials(ee):
        raise EEError('The sign-in did not finish. Try again and complete it in the browser.')


def initialise(ee, project, force=False):
    """Initialise Earth Engine for ``project`` once (cached), then check it with a tiny request."""
    global _initialised_project
    project = (project or '').strip()
    if not project:
        raise EEError('Enter your Google Cloud project ID first (at the top of the S2 Link panel).')
    with _lock:
        if _initialised_project == project and not force:
            return
        if not has_credentials(ee):
            raise EEError('You are not signed in to Earth Engine yet. Click "Sign in with Google".')
        ee.Initialize(project=project)
        ee.Number(1).getInfo()
        _initialised_project = project


def test_connection(ee, project):
    """Initialise (forced) and return a short description. Raises on failure."""
    initialise(ee, project, force=True)
    return {'project': project, 'ee_version': getattr(ee, '__version__', '?')}


def initialised_project():
    return _initialised_project
