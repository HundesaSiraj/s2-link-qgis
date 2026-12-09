"""Background tasks. Every Earth Engine call runs here, never on the GUI thread.

``run_in_background(name, fn, on_done)`` runs ``fn(task)`` in a QgsTask; ``on_done(result)`` is called on the GUI
thread with ``{'ok': bool, 'value': ..., 'error': str, 'detail': str}``. ``fn`` must not touch widgets or the
project's layers; pass plain data in and out.
"""

import traceback

from qgis.core import QgsApplication, QgsMessageLog, Qgis, QgsTask
from qgis.PyQt.QtCore import QObject, pyqtSignal

from ..core import ee_env

LOG_TAG = 'S2 Link'
_running = set()            # keep tasks referenced until they finish (else they can be garbage-collected)


class Cancelled(Exception):
    pass


class Relay(QObject):
    done = pyqtSignal(object)


class FunctionTask(QgsTask):
    def __init__(self, name, fn, cancellable=True):
        super().__init__('S2 Link: ' + name, QgsTask.Flag.CanCancel)
        self.cancellable = cancellable     # a blocking call (e.g. browser sign-in) cannot stop half-way
        self.fn = fn
        self.relay = Relay()
        self.result = {'ok': False, 'value': None, 'error': None, 'detail': None}

    def run(self):  # worker thread
        try:
            self.result['value'] = self.fn(self)
            self.result['ok'] = True
            return True
        except Cancelled:
            self.result['error'] = 'Cancelled.'
            return False
        except Exception as e:  # noqa: BLE001 (report everything to the user)
            self.result['error'] = ee_env.explain(e)
            self.result['detail'] = traceback.format_exc(limit=4)
            return False

    def check_cancel(self):
        if self.isCanceled():
            raise Cancelled()

    def finished(self, ok):  # GUI thread
        if not ok and self.result['detail']:
            QgsMessageLog.logMessage(f'{self.description()} failed: {self.result["error"]}\n{self.result["detail"]}',
                                     LOG_TAG, Qgis.MessageLevel.Warning)
        _running.discard(self)
        self.relay.done.emit(self.result)


def run_in_background(name, fn, on_done, cancellable=True):
    task = FunctionTask(name, fn, cancellable)
    task.relay.done.connect(on_done)
    _running.add(task)
    QgsApplication.taskManager().addTask(task)
    return task


def cancel_all():
    for t in list(_running):
        t.cancel()


def log(msg, level=Qgis.MessageLevel.Info):
    QgsMessageLog.logMessage(msg, LOG_TAG, level)
