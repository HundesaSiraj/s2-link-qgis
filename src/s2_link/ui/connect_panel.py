"""Earth Engine connection panel, at the top of the dock (below the header line).

Not connected: the user TYPES their own Cloud project ID + Connect; Sign in with Google.
Connected: one compact line ("Connected · <project> · Change"). The rest of the dock unlocks only when connected.

Privacy rule (decision D-13): the plugin never reads, suggests or ships a project ID. The ID the user types is kept
only in their own QGIS profile (QgsSettings), and only if "Remember on this computer" is ticked.
"""

from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from . import style
from ..core import ee_env
from ..qgis_io import settings, task


def run_connection_test(project, on_done):
    """Background connection test; on_done(result) on the GUI thread."""
    def work(t):
        ee = ee_env.load_ee(settings.ee_extlibs_candidates())
        return ee_env.test_connection(ee, project)
    return task.run_in_background('Earth Engine connection test', work, on_done)


def _hint(text, name='hint'):
    lbl = QLabel(text)
    lbl.setObjectName(name)
    lbl.setWordWrap(True)
    return lbl


class ConnectPanel(QFrame):
    """state(state, text): 'off' | 'busy' | 'ok' | 'bad' for the header badge."""

    stateChanged = pyqtSignal(str, str)
    connected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('connectPanel')
        self.project_id = ''
        self.is_connected = False
        self._busy = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.setSpacing(6)

        # ---- full form (not connected) ----------------------------------------------------------------------
        self.form = QWidget()
        f = QVBoxLayout(self.form)
        f.setContentsMargins(0, 0, 0, 0)
        f.setSpacing(6)
        f.addWidget(_hint('Connect your Earth Engine account', 'cardTitle'))
        row = QHBoxLayout()
        self.project = QLineEdit(settings.ee_project())
        self.project.setPlaceholderText('Google Cloud project ID')
        self.project.setClearButtonEnabled(True)
        self.btn_connect = QPushButton('Connect')
        self.btn_connect.setObjectName('primary')
        row.addWidget(self.project, 1)
        row.addWidget(self.btn_connect)
        f.addLayout(row)
        self.remember = QCheckBox('Remember on this computer')
        self.remember.setChecked(settings.remember_project())
        self.remember.setToolTip('Kept only in your own QGIS profile on this computer, never in the plugin files.')
        f.addWidget(self.remember)
        self.message = _hint('')
        self.message.hide()
        f.addWidget(self.message)
        help_row = QHBoxLayout()
        self.btn_signin = QPushButton('Sign in with Google')
        self.btn_signin.setObjectName('secondary')
        self.btn_signin.setToolTip('Opens your browser. Needed once per computer, or when the sign-in expires.')
        info = _hint(f'Use the project <b>ID</b> of a Cloud project registered for Earth Engine '
                     f'(<a href="{ee_env.ACCESS_URL}">how to get access</a>). Free for non-commercial use.')
        info.setOpenExternalLinks(True)
        help_row.addWidget(info, 1)
        help_row.addWidget(self.btn_signin, 0, Qt.AlignmentFlag.AlignTop)
        f.addLayout(help_row)
        outer.addWidget(self.form)

        # ---- compact line (connected) -----------------------------------------------------------------------
        self.compact = QWidget()
        c = QHBoxLayout(self.compact)
        c.setContentsMargins(0, 0, 0, 0)
        self.compact_text = _hint('', 'connectedText')
        self.btn_change = QPushButton('Change')
        self.btn_change.setObjectName('link')
        self.btn_change.setCursor(Qt.CursorShape.PointingHandCursor)
        c.addWidget(self.compact_text, 1)
        c.addWidget(self.btn_change)
        self.compact.hide()
        outer.addWidget(self.compact)

        self.btn_connect.clicked.connect(self.connect_now)
        self.project.returnPressed.connect(self.connect_now)
        self.btn_signin.clicked.connect(self.sign_in)
        self.btn_change.clicked.connect(self.show_form)
        self.stateChanged.emit('off', 'Not connected')

    # ---- helpers ---------------------------------------------------------------------------------------------
    def _alive(self):
        return not sip.isdeleted(self)

    def _say(self, text, state=None):
        if not text:
            self.message.hide()
            return
        self.message.setText(text)
        self.message.setObjectName('chip' if state else 'hint')
        style.set_state(self.message, state or '')
        self.message.show()

    def _set_busy(self, busy):
        self._busy = busy
        for w in (self.btn_connect, self.btn_signin, self.project):
            w.setEnabled(not busy)

    def show_form(self):
        self.compact.hide()
        self.form.show()
        self.project.setFocus()

    def toggle(self):
        if self.form.isVisible() and self.is_connected:
            self.form.hide()
            self.compact.show()
        else:
            self.show_form()

    # ---- start-up --------------------------------------------------------------------------------------------
    def start(self):
        """When the dock opens: connect by itself only if the user chose to remember their project ID."""
        self._check_signed_in()
        if settings.ee_project():
            self.connect_now()
        else:
            self.stateChanged.emit('off', 'Not connected')

    def _check_signed_in(self):
        """Only checks THAT a Google sign-in exists on this computer; reads nothing from it."""
        def work(t):
            ee = ee_env.load_ee(settings.ee_extlibs_candidates())
            return {'signed_in': ee_env.has_credentials(ee)}

        def done(r):
            if not self._alive():
                return
            if not r['ok']:
                self._say(r['error'], 'bad')
                return
            v = r['value']
            if not v['signed_in'] and not self.is_connected:
                self._say('Not signed in to Earth Engine on this computer yet: click "Sign in with Google".', 'warn')
        task.run_in_background('checking the Google sign-in', work, done)

    # ---- actions ---------------------------------------------------------------------------------------------
    def connect_now(self):
        if self._busy:
            return
        project = self.project.text().strip()
        if not project:
            self._say('Enter your Google Cloud project ID first.', 'bad')
            return
        self._say('Connecting to Earth Engine…', 'warn')
        self._set_busy(True)
        self.stateChanged.emit('busy', 'Connecting…')
        run_connection_test(project, self._tested)

    def _tested(self, r):
        if not self._alive():
            return
        self._set_busy(False)
        if r['ok']:
            self.project_id = r['value']['project']
            settings.set_remember_project(self.remember.isChecked())
            settings.set_ee_project(self.project_id if self.remember.isChecked() else '')
            self.is_connected = True
            self._say('')
            self.compact_text.setText(f'✔ Connected to Earth Engine · {self.project_id}')
            self.form.hide()
            self.compact.show()
            self.stateChanged.emit('ok', 'Connected')
            self.connected.emit(self.project_id)
        else:
            self.is_connected = False
            self.show_form()
            self._say(r['error'], 'bad')
            self.stateChanged.emit('bad', 'Not connected')

    def sign_in(self):
        self._set_busy(True)
        self._say('Complete the Google sign-in in your browser, then come back here…', 'warn')

        def work(t):
            ee = ee_env.load_ee(settings.ee_extlibs_candidates())
            ee_env.authenticate(ee)
            return True

        def done(r):
            if not self._alive():
                return
            self._set_busy(False)
            if r['ok']:
                self._say('Signed in. Now type your project ID and click Connect.', '')
            else:
                self._say(r['error'], 'bad')
        task.run_in_background('Google sign-in', work, done, cancellable=False)
